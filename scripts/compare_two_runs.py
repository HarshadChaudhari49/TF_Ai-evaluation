"""Compare two models on the same submissions (model against model, NOT against mentors).

    python scripts/compare_two_runs.py gemini-3.1-flash-lite gpt-6-luna [prompt-version]

Reads the saved results in data/output/evaluations/cache. Prices are the ones in integration/dual_model_runner.py
and are estimates, not a bill.
"""

from __future__ import annotations

import collections
import glob
import json
import os
import re
import statistics as st
import sys
from pathlib import Path

CACHE = Path(__file__).resolve().parents[1] / "data" / "output" / "evaluations" / "cache"
RATINGS = ["Outstanding", "Very Good", "Good", "Needs Improvement", "Incomplete"]
RANK = {r: i for i, r in enumerate(RATINGS)}
PRICE = {"gemini-3.1-flash-lite": (0.25, 1.50), "gpt-6-luna": (0.10, 0.50)}  # USD per 1M tokens (input, output)


def load(model: str, prompt: str) -> dict[str, tuple[dict, int]]:
    out = {}
    for f in glob.glob(str(CACHE / f"a*_{model}_{prompt}*.json")):
        d = json.load(open(f, encoding="utf-8"))
        out[d["submission_key"]["digest"]] = (d, int(re.match(r"a(\d)_", os.path.basename(f)).group(1)))
    return out


def ratings(d: dict) -> dict[str, str]:
    return {c["id"]: c["rating"] for c in d["result"]["criteria"]}


def main(a: str, b: str, prompt: str = "evaluation_system_v4") -> None:
    A, B = load(a, prompt), load(b, prompt)
    both = sorted(set(A) & set(B))
    print(f"evaluated: {a} {len(A)} | {b} {len(B)} | both {len(both)}")
    exact = within = total = same = 0
    diffs, per_a = [], collections.defaultdict(lambda: [0, 0])
    for k in both:
        (da, asg), (db, _) = A[k], B[k]
        ra, rb = ratings(da), ratings(db)
        for q in ra:
            total += 1
            e = ra[q] == rb[q]
            exact += e
            within += abs(RANK[ra[q]] - RANK[rb[q]]) <= 1
            per_a[(asg, q)][0] += e
            per_a[(asg, q)][1] += 1
        if da["result"]["decision"] == db["result"]["decision"]:
            same += 1
        else:
            diffs.append((asg, k[:6], da["result"]["decision"], db["result"]["decision"]))
    print(f"rating exact agreement {exact}/{total} = {exact / total:.0%}; within one level {within}/{total} = {within / total:.0%}")
    print(f"decision agreement {same}/{len(both)} = {same / len(both):.0%}")
    print("decision disagreements (assignment, key, first model, second model):", diffs)
    print("exact agreement by assignment and question:", {f"A{a_}.{q}": f"{x}/{n}" for (a_, q), (x, n) in sorted(per_a.items())})
    for name, M in ((a, A), (b, B)):
        mix = collections.Counter(r for d, _ in M.values() for r in ratings(d).values())
        n = sum(mix.values())
        dec = collections.Counter(d["result"]["decision"] for d, _ in M.values())
        secs = [d["usage"]["seconds"] for d, _ in M.values() if d["usage"]["seconds"] < 600]
        ti = sum(d["usage"]["input_tokens"] for d, _ in M.values())
        to = sum(d["usage"]["output_tokens"] for d, _ in M.values())
        cost = ti / 1e6 * PRICE[name][0] + to / 1e6 * PRICE[name][1] if name in PRICE else float("nan")
        print(f"\n{name}\n  decisions {dict(dec)}\n  rating mix { {r: f'{mix[r] / n:.0%}' for r in RATINGS} }")
        print(f"  median seconds {st.median(secs):.1f} | tokens in {ti:,} out {to:,} | estimated cost ${cost:.2f}")


if __name__ == "__main__":
    main(*sys.argv[1:])
