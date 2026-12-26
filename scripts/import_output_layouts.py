"""Read the platform sheet layouts (sections 11.3 to 11.5 of the Master Instruction Prompt) into config/layouts/platform.json.

    python scripts/import_output_layouts.py --prompt "Master_instruction_prompt.docx"

The column names and their order are copied from the document's tables, quirks included (Assignment 2 repeats
Problem Statement Id, Assignment 3 skips rating number 3 and numbers its feedback column 4).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import docx

ROOT = Path(__file__).resolve().parents[1]
TABLE_HEAD = ["No.", "Column name", "What to enter"]


def clean(text: str) -> str:
    text = (text.replace("“", '"').replace("”", '"').replace("‘", "'").replace("’", "'")
            .replace(" ", " "))
    return "\n".join(line.strip() for line in text.strip().splitlines())


def rubric_areas(rubric_dir: Path) -> dict[str, dict[str, str]]:
    """assignment -> {question name (lower case): question id}, from the imported rubric files."""
    out = {}
    for a in ("1", "2", "3"):
        r = json.loads((rubric_dir / f"assignment_{a}.json").read_text(encoding="utf-8"))
        out[a] = {q["area"].strip().lower(): q["id"] for q in r["questions"]}
    return out


def parse(prompt_doc: Path, rubric_dir: Path = ROOT / "config" / "rubrics" / "v2") -> dict[str, list[dict]]:
    areas = rubric_areas(rubric_dir)
    d = docx.Document(str(prompt_doc))
    tables = [t for t in d.tables if [clean(c.text) for c in t.rows[0].cells] == TABLE_HEAD]
    if len(tables) != 3:
        raise SystemExit(f"expected 3 column tables (assignments 1 to 3), found {len(tables)}")
    out: dict[str, list[dict]] = {}
    for assignment, table in zip(("1", "2", "3"), tables):
        cols = []
        for row in table.rows[1:]:
            _, header, enter = (clean(c.text) for c in row.cells)
            if enter.startswith("Copy from"):
                cols.append({"header": header, "kind": "source"})
            elif enter.startswith("One official rating"):
                # Matched to the rubric by the question's NAME: the printed numbers and the order can differ from the rubric
                text = re.sub(r"^\d\.\s*", "", header).strip().lower()
                # the header is the question name, optionally followed by the question text in brackets
                match = [name for name in sorted(areas[assignment], key=len, reverse=True) if text.startswith(name)]
                if not match:
                    raise SystemExit(f"Assignment {assignment}: column {header.splitlines()[0]!r} is not a question in the rubric "
                                     f"({sorted(areas[assignment])}). Import the rubric first.")
                cols.append({"header": header, "kind": "rating", "question": areas[assignment][match[0]]})
            elif enter.startswith("Feedback"):
                cols.append({"header": header, "kind": "feedback"})
            elif enter.startswith("Accepted"):
                cols.append({"header": header, "kind": "status"})
            else:
                raise SystemExit(f"Assignment {assignment}: do not know what to do with {header!r} -> {enter!r}")
        out[assignment] = cols
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--prompt", type=Path, required=True)
    args = ap.parse_args()
    layouts = parse(args.prompt)
    out = ROOT / "config" / "layouts" / "platform.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(layouts, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    for a, cols in layouts.items():
        print(f"Assignment {a}: {len(cols)} columns -> " + " | ".join(c["header"].split("\n")[0][:30] for c in cols))
    print(f"wrote {out.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
