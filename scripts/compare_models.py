"""Run the same Assignment 1 submissions through several Gemini models and compare.

Usage: python scripts/compare_models.py model1,model2,... [N]
Full outputs go to data/output/model_comparison/ (git-ignored). Console shows ratings only.
"""

from __future__ import annotations

import json
import random
import sys
import time

from dotenv import load_dotenv

from tf_eval.access.drive import OK, fetch_public, sniff_kind
from tf_eval.access.links import extract_urls
from tf_eval.evaluation.gemini import EvaluationFailed, evaluate_pdf
from tf_eval.evaluation.prompt_builder import ProblemContext, build_task, load_system_prompt
from tf_eval.evaluation.schema import check_against_rubric
from tf_eval.identity.assignments import assignment_number
from tf_eval.importing import columns as C
from tf_eval.importing.excel_reader import read_source_table
from tf_eval.knowledge.rubric import load_rubric
from tf_eval.settings import DEFAULT_INPUT, OUTPUT_DIR

load_dotenv()
models = sys.argv[1].split(",")
n = int(sys.argv[2]) if len(sys.argv) > 2 else 4

rubric = load_rubric(1)
system = load_system_prompt()
out_dir = OUTPUT_DIR / "model_comparison"
out_dir.mkdir(parents=True, exist_ok=True)

rows = [
    r for r in read_source_table(DEFAULT_INPUT).rows
    if assignment_number(r.get(C.SUBMISSION_NAME)) == 1
    and not r.get(C.STUDENT_EMAIL).endswith("@talentfarm.ai")
    and extract_urls(r.get(C.SUBMITTED_LINK))
]
random.Random(11).shuffle(rows)

samples = []
for r in rows:
    if len(samples) == n:
        break
    res = fetch_public(extract_urls(r.get(C.SUBMITTED_LINK))[0])
    if res.status == OK and sniff_kind(res.data) == "pdf":
        samples.append((r, res.data))
    time.sleep(0.5)

for r, pdf in samples:
    ps = ProblemContext(r.get(C.PS_ID), r.get(C.PS_NAME))
    task = build_task(rubric, ps, r.get(C.TEAM_NAME))
    print(f"\n== row {r.row_number} | PDF {len(pdf)//1024} KB | PS: {ps.ps_name}")
    for m in models:
        try:
            result, usage = evaluate_pdf(pdf, system, task, m)
            check_against_rubric(result, rubric)
            ratings = " ".join(f"{c.id}={c.rating}" for c in result.criteria)
            print(f"  {m:22} {usage.seconds:5}s in={usage.input_tokens} out={usage.output_tokens} "
                  f"try={usage.attempts} | {ratings} | align={result.platform_alignment} | decision={result.decision}")
            (out_dir / f"row{r.row_number}_{m}.json").write_text(
                json.dumps({"usage": usage.__dict__, "result": result.model_dump()}, indent=2), encoding="utf-8")
        except (EvaluationFailed, ValueError) as e:
            print(f"  {m:22} FAILED: {str(e)[:160]}")
