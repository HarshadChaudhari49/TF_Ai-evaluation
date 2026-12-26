"""Check that what the AI is given matches the uploaded rubric and prompt documents, word for word.

    python scripts/audit_rubric.py [--rubric data/input/rubric_draft_2.docx] [--prompt data/input/Master_instruction_prompt.docx]

1. Every question, review point, strength, gap, deliverable and learning objective in the rubric document must appear
   in the text the AI receives for that assignment.
2. Every line of the general sections of both documents must appear in the system prompt (except the remark lines, which
   are removed on purpose, and the output-layout section, which the program handles).
3. Nothing from the old rubric may be left behind (page limits, buddy review, submission mode, remarks).
Exit status 0 = everything matches, 1 = something is missing or left over.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "src"))

import import_instruction_docs as imp  # noqa: E402

from tf_eval.evaluation.prompt_builder import ProblemContext, build_task, load_system_prompt  # noqa: E402
from tf_eval.knowledge.rubric import load_rubric  # noqa: E402

PREFIXES = {"Evaluation question:": "question", "Review evidence such as:": "review",
            "Stronger performance:": "stronger", "Common gaps to check:": "gaps"}


def squash(text: str) -> str:
    text = re.sub(r"^[-#|\s]+", "", text.strip())
    return re.sub(r"\s+", " ", text.replace("|", " ")).strip().lower()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--rubric", type=Path, default=ROOT / "data/input/rubric_draft_2.docx")
    ap.add_argument("--prompt", type=Path, default=ROOT / "data/input/Master_instruction_prompt.docx")
    args = ap.parse_args()
    problems: list[str] = []
    checked = 0

    # ---- 1. the assignment sections ----
    secs = imp.sections(list(imp.blocks(args.rubric)))
    for n in (1, 2, 3):
        key = next(k for k in secs if k.startswith(f"Assignment {n} -"))
        task = squash(build_task(load_rubric(n), ProblemContext("x", "y", "d"), "T", cohort="SoE-1"))
        mode, wanted = None, []
        for kind, val in secs[key]:
            if kind == "h2":
                mode = "d" if val.startswith("Required") else ("c" if val.startswith("Mentor Review") else None)
                if val.startswith("Separate Buddy"):
                    break
                continue
            if kind not in ("p", "li", "criterion"):
                continue
            if val.startswith("Learning objective:"):
                wanted.append(("learning objective", val.split(":", 1)[1]))
            elif val.startswith("Required deliverables"):
                mode = "d"
            elif mode == "d":
                wanted.append(("deliverable", val))
            elif mode == "c":
                if re.match(r"^\d\.\s+\S", val) and not val.startswith(tuple(PREFIXES)):
                    wanted.append(("question name", re.sub(r"^\d\.\s*", "", val)))
                for prefix, field in PREFIXES.items():
                    if val.startswith(prefix):
                        text = val[len(prefix):]
                        parts = [p for p in re.split(r";\s*", text) if p.strip()] if field == "review" else [text]
                        wanted += [(field, p.strip().rstrip(".")) for p in parts]
        for what, text in wanted:
            checked += 1
            if squash(text.replace("“", '"').replace("”", '"').replace("’", "'")) not in task:
                problems.append(f"Assignment {n}: the AI does not receive this {what}: {text[:110]!r}")
        if "overall status: accept / resubmit" in " ".join(squash(v) for k, v in secs[key] if k == "p") and not load_rubric(n).has_status:
            problems.append(f"Assignment {n}: the rubric has an Accept / Resubmit field but the program has none")

    # ---- 2. the general sections of both documents ----
    prompt_text = squash(load_system_prompt())
    master = imp.sections(list(imp.blocks(args.prompt)))
    rub = imp.sections(list(imp.blocks(args.rubric)))
    general = []
    for k, items in master.items():
        if not k.startswith("11."):  # section 11 is the Excel layout, produced by the program
            general += [(f"prompt document, {k[:34]}", it) for it in items]
    for starts in ("1. Evaluation purpose", "3. Cohort-based calibration", "4. Official rating scale", "7. Accept / Resubmit decision guidance"):
        k = next(x for x in rub if x.startswith(starts))
        general += [(f"rubric document, {k[:34]}", it) for it in rub[k]]
    k = next(x for x in rub if x.startswith("5. Evidence handling"))
    on = False
    for kind, val in rub[k]:
        on = (val.startswith("Evidence categories")) if kind == "h2" else on
        if on:
            general.append(("rubric document, evidence categories", (kind, val)))
    for where, (kind, val) in general:
        rows = ([" ".join(r) for r in val] if kind == "table" else [val])
        for line in rows:
            if re.search(r"remark", line, re.I):  # removed on purpose
                continue
            checked += 1
            line = line.replace("Step 11 – Final decision", "Step 10 – Final decision")  # renumbered when the remark step was removed
            if squash(line.replace("’", "'")) not in prompt_text and squash(line) not in prompt_text.replace("|", " "):
                problems.append(f"system prompt is missing a line from the {where}: {line[:110]!r}")

    # ---- 3. nothing old left behind ----
    # A term is a leftover only if the current documents no longer contain it (a general sentence in your own rubric that
    # still mentions "pages" or "Buddy Review" is not a leftover).
    docs_text = squash(" ".join((v if isinstance(v, str) else " ".join(" ".join(r) for r in v)) for secs_ in (master, rub)
                                for items in secs_.values() for _, v in items))
    everything = prompt_text + " " + " ".join(squash(build_task(load_rubric(n), ProblemContext("x", "y", "d"), "T")) for n in (1, 2, 3))
    for stale in ("pages", "buddy review", "submission mode", "rubric status", "remark", "peer-check"):
        if stale in everything and stale not in docs_text:
            i = everything.index(stale)
            problems.append(f"left over from the old rubric ({stale!r}): ...{everything[max(0, i - 60): i + 80]}...")
        elif stale == "remark" and stale in everything.replace("do not write a remark of any kind", ""):
            problems.append("a remark instruction is still in what the AI receives")
    print(f"Audit: {checked} lines of your documents checked against what the AI receives.")
    if problems:
        print(f"{len(problems)} problem(s):")
        for p in problems[:40]:
            print("  -", p)
        return 1
    print("Everything in the rubric and prompt documents reaches the AI, and nothing from the old version is left.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
