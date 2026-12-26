"""Problem statement descriptions, looked up for the problem a team selected.

Sources: the PS Index workbook (PS number, title, one-line subtitle) and the Description document (full text, one
section per PS number).

How a submission's problem is found (first rule that works):
1. TITLE: the problem name equals a title in the index or a heading in the Word file; both lead to the same PS number, and the
   number leads to the Word section. (Crop Monitoring: the index says "Crop monitoring using Computer Vision", the Word
   file says "Crop Monitoring"; both are known for PS-018.)
2. PARTIAL TITLE: the name and exactly one known title contain each other.
3. SAME PROBLEM ID ELSEWHERE: the name is not a known problem (a data-entry slip, e.g. the team name typed into the problem
   cell) but the platform's own problem id appears in another submission from the same team with a known name.
4. Otherwise nothing is found, and the caller is told so.
When several problem statements share one title (Smart Grids) every one is sent and the model says which the team chose.
The index and the Word file disagree on which Smart Grids is 101 or 102, so numbers are never trusted over titles there.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

MAX_CHARS = 6000
ALIASES_FILE = Path(__file__).resolve().parents[3] / "config" / "problem_aliases.json"
MIN_PARTIAL_CHARS = 10  # a shorter title is too generic to match by overlap
# "PS-036 Emergency Blood Donation", and also "PS-160Children Navigating ..." (39 headings in the real file have no space)
_HEADING = re.compile(r"^PS\s*-\s*(\d{3})\s*(\S.*)$")
_STOP = ("Evidence and Further Reading",)  # reference lists add length, not meaning


def norm_title(title: str) -> str:
    t = re.sub(r"\(\d+\)\s*$", "", (title or "").replace('"', "").replace("“", "").replace("”", ""))
    t = re.sub(r"\s*-\s*", "-", t)  # "Financial Inclusion - Farmers" and "Financial Inclusion -Farmers" are the same title
    return re.sub(r"\s+", " ", t).strip().lower()


@dataclass(frozen=True)
class ProblemEntry:
    number: int
    title: str
    text: str  # full description when the document has one, else the index subtitle
    full: bool  # False when only the one-line subtitle was available


TITLE, PARTIAL, SAME_ID, NOT_FOUND = "title", "partial title", "same problem id elsewhere", "not found"


@dataclass(frozen=True)
class Resolution:
    entries: tuple[ProblemEntry, ...]
    method: str
    note: str = ""  # why this match was made, for the prompt and for reports


class ProblemBank:
    def __init__(self, entries: list[ProblemEntry], aliases: dict[str, int] | None = None):
        """aliases: another normalised title -> PS number (for example the index's title for a number the Word file names differently)."""
        self._entries = list(entries)
        self._by_title: dict[str, list[ProblemEntry]] = {}
        for e in self._entries:
            self._by_title.setdefault(norm_title(e.title), []).append(e)
        by_number: dict[int, ProblemEntry] = {}
        for e in self._entries:
            by_number.setdefault(e.number, e)
        for title, number in (aliases or {}).items():
            if number in by_number and by_number[number] not in self._by_title.setdefault(title, []):
                self._by_title[title].append(by_number[number])
        self._id_names: dict[str, set[str]] = {}

    def __len__(self) -> int:
        return len(self._entries)

    # ---- finding ----
    def find(self, ps_name: str) -> list[ProblemEntry]:
        """Exact title match only (index title or Word heading)."""
        return self._by_title.get(norm_title(ps_name), [])

    def _partial(self, ps_name: str) -> list[ProblemEntry]:
        name = norm_title(ps_name)
        if len(name) < MIN_PARTIAL_CHARS:
            return []
        hits: dict[int, ProblemEntry] = {}
        for title, entries in self._by_title.items():
            if len(title) >= MIN_PARTIAL_CHARS and (title in name or name in title):
                for e in entries:
                    hits.setdefault(e.number, e)
        return list(hits.values()) if len(hits) == 1 else []  # more than one candidate: do not guess

    def learn_ids(self, pairs: Iterable[tuple[str, str]]) -> None:
        """Remember which known problem each platform problem id belongs to, from rows whose name is a known problem."""
        for ps_id, ps_name in pairs:
            ps_id = (ps_id or "").strip().lower()
            if ps_id and self.resolve(ps_name).method in (TITLE, PARTIAL):
                self._id_names.setdefault(ps_id, set()).add(ps_name)

    def resolve(self, ps_name: str, ps_id: str | None = None) -> Resolution:
        found = self.find(ps_name)
        if found:
            return Resolution(tuple(found), TITLE)
        part = self._partial(ps_name)
        if part:
            e = part[0]
            return Resolution(tuple(part), PARTIAL, f"The submission lists the problem as '{ps_name}'. It was matched to problem "
                              f"statement PS-{e.number:03d} '{e.title}' because the names overlap.")
        known = {name: self.resolve(name) for name in sorted(self._id_names.get((ps_id or "").strip().lower(), ()))}
        numbers = {tuple(sorted(e.number for e in r.entries)) for r in known.values() if r.entries}
        if len(numbers) == 1:  # every earlier submission with this id agrees; if they disagree, do not guess
            name, other = next((n, r) for n, r in known.items() if r.entries)
            e = other.entries[0]
            return Resolution(other.entries, SAME_ID, (
                f"The submission's problem cell says '{ps_name}', which is not a known problem (it looks like a data-entry slip). "
                f"The same platform problem id appears in another submission from this team as '{name}', so problem statement "
                f"PS-{e.number:03d} '{e.title}' is used."))
        return Resolution((), NOT_FOUND)

    # ---- for the prompt ----
    def describe(self, ps_name: str, ps_id: str | None = None) -> str | None:
        """Text for the prompt, or None when the problem cannot be found."""
        res = self.resolve(ps_name, ps_id)
        if not res.entries:
            return None
        if len(res.entries) == 1:
            body = res.entries[0].text
        else:
            parts = [f"Option {chr(65 + i)} (problem statement {e.number}): {e.text}" for i, e in enumerate(res.entries)]
            body = (f"{len(res.entries)} different problem statements share this name and the dashboard does not say which one "
                    "the team chose. First decide which one the team's document is about, say which in alignment_note, and judge "
                    "alignment against that one only.\n\n" + "\n\n".join(parts))
        return f"Note: {res.note}\n\n{body}" if res.note else body

    def display_name(self, ps_name: str, ps_id: str | None = None) -> str:
        """The problem name to show the model: the real title when the submission's own name was a slip or a partial name."""
        res = self.resolve(ps_name, ps_id)
        if res.method in (PARTIAL, SAME_ID) and len(res.entries) == 1:
            return res.entries[0].title
        return ps_name


def _read_document(path: Path) -> list[ProblemEntry]:
    import docx  # python-docx, in the 'bank' extra

    entries: list[ProblemEntry] = []
    number = title = None
    lines: list[str] = []

    def close() -> None:
        if number is not None:
            entries.append(ProblemEntry(number, title, _clean(lines), True))

    for p in docx.Document(str(path)).paragraphs:
        text = p.text.strip()
        m = _HEADING.match(text)
        if m:
            close()
            number, title, lines = int(m.group(1)), m.group(2).strip(), []
        elif text and number is not None:
            lines.append(text)
    close()
    return entries


def _clean(lines: list[str]) -> str:
    out: list[str] = []
    for line in lines:
        if line.startswith(_STOP):
            break
        out.append(line)
    return "\n".join(out)[:MAX_CHARS]


def _read_index(path: Path) -> list[tuple[int, str, str]]:
    import openpyxl

    ws = openpyxl.load_workbook(path, read_only=True, data_only=True)["PS Creation"]
    rows = []
    for r in list(ws.iter_rows(values_only=True))[1:]:
        if r[1] and r[3]:
            rows.append((int(re.sub(r"\D", "", str(r[1]))), str(r[3]), str(r[4] or "")))
    return rows


def _read_aliases(path: Path, known_numbers: set[int]) -> dict[str, int]:
    """Confirmed name -> PS number pairs. An entry whose number is not in the index is an error, not something to ignore."""
    if not Path(path).exists():
        return {}
    out: dict[str, int] = {}
    for item in json.loads(Path(path).read_text(encoding="utf-8")).get("aliases", []):
        if item["ps_number"] not in known_numbers:
            raise ValueError(f"{Path(path).name}: {item['name']!r} points to PS-{item['ps_number']:03d}, which is not in the index")
        out[norm_title(item["name"])] = item["ps_number"]
    return out


def load_problem_bank(index_path: Path, document_path: Path, aliases_path: Path = ALIASES_FILE) -> ProblemBank:
    """One entry per PS number: the Word section when there is one, else the index's one-line subtitle.
    The index title is remembered too when the Word file names the same number differently."""
    entries = _read_document(document_path)
    sections = {e.number: e for e in entries}
    aliases: dict[str, int] = {}
    for number, title, subtitle in _read_index(index_path):
        if number not in sections:
            if subtitle.strip():
                entries.append(ProblemEntry(number, title, subtitle.strip(), False))
        elif norm_title(title) != norm_title(sections[number].title):
            aliases[norm_title(title)] = number
    aliases.update(_read_aliases(aliases_path, {e.number for e in entries}))
    return ProblemBank(entries, aliases)
