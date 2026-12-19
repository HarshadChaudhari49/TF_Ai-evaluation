"""Check that quotes cited as evidence in saved model results really exist in the PDFs.

Usage: python scripts/verify_evidence.py model1,model2
Reads data/output/model_comparison/row<N>_<model>.json, re-fetches each submission's PDF.
"""

from __future__ import annotations

import json
import sys
import time

from tf_eval.access.drive import OK, fetch_public
from tf_eval.access.links import extract_urls
from tf_eval.importing import columns as C
from tf_eval.importing.excel_reader import read_source_table
from tf_eval.qc.evidence_check import check_quotes, pdf_text
from tf_eval.settings import DEFAULT_INPUT, OUTPUT_DIR

models = sys.argv[1].split(",")
folder = OUTPUT_DIR / "model_comparison"
by_row = {r.row_number: r for r in read_source_table(DEFAULT_INPUT).rows}

row_numbers = sorted({int(p.name.split("_")[0][3:]) for p in folder.glob("row*_gemini-*.json")})
texts = {}
for n in row_numbers:
    res = fetch_public(extract_urls(by_row[n].get(C.SUBMITTED_LINK))[0])
    texts[n] = pdf_text(res.data) if res.status == OK else ""
    time.sleep(0.5)
print("PDF text length per row (low = image-heavy):", {n: len(t) for n, t in texts.items()})

for m in models:
    total = found = with_quote = criteria = 0
    missing = []
    for n in row_numbers:
        path = folder / f"row{n}_{m}.json"
        if not path.exists():
            continue
        for c in json.loads(path.read_text(encoding="utf-8"))["result"]["criteria"]:
            criteria += 1
            checks = check_quotes(c["evidence"], texts[n])
            if checks:
                with_quote += 1
            for q in checks:
                total += 1
                found += q.found
                if not q.found:
                    missing.append((n, c["id"], q.quote[:110]))
    print(f"\n{m}: {criteria} criteria | {with_quote} cite a quote | quotes checked={total} found={found} missing={total - found}")
    for row in missing:
        print("   NOT FOUND:", row)
