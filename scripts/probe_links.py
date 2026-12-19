"""Probe a sample of submitted links to see how many open without a login.

Prints only counts, never student content. Usage: python scripts/probe_links.py [N] [assignment]
"""

from __future__ import annotations

import random
import sys
import time
from collections import Counter

from tf_eval.access.drive import OK, fetch_public, sniff_kind
from tf_eval.access.links import extract_urls
from tf_eval.identity.assignments import assignment_number
from tf_eval.importing import columns as C
from tf_eval.importing.excel_reader import read_source_table
from tf_eval.settings import DEFAULT_INPUT

n = int(sys.argv[1]) if len(sys.argv) > 1 else 40
only = int(sys.argv[2]) if len(sys.argv) > 2 else None

rows = [
    r for r in read_source_table(DEFAULT_INPUT).rows
    if extract_urls(r.get(C.SUBMITTED_LINK))
    and (only is None or assignment_number(r.get(C.SUBMISSION_NAME)) == only)
]
random.Random(7).shuffle(rows)

status, types, details = Counter(), Counter(), Counter()
for r in rows[:n]:
    res = fetch_public(extract_urls(r.get(C.SUBMITTED_LINK))[0])
    status[res.status] += 1
    if res.status == OK:
        types[sniff_kind(res.data)] += 1
    else:
        details[(res.status, res.detail)] += 1
    time.sleep(0.7)  # be polite

print(f"Probed {min(n, len(rows))} links" + (f" for assignment {only}" if only else ""))
print("Status:", dict(status))
print("Real file types of readable links:", dict(types))
print("Why others failed:", dict(details))
