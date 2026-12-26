"""The saved evaluation of each submission for one model and prompt version (from the database, or from old JSON files)."""

from __future__ import annotations

import glob
import json
import os
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path


@dataclass(frozen=True)
class SavedResult:
    key: str  # submission key digest
    assignment: int
    data: dict  # the whole saved record (result, usage, quote check, model, prompt version)
    evaluated_at: str  # 'YYYY-MM-DD HH:MM'

    @property
    def result(self) -> dict:
        return self.data["result"]

    @property
    def ratings(self) -> dict[str, str]:
        return {c["id"]: c["rating"] for c in self.result["criteria"]}


def load_saved(cache_dir: Path, model: str, prompt_version: str) -> dict[str, SavedResult]:
    """From the old JSON files. One entry per submission; if evaluated more than once, the newest file wins."""
    out: dict[str, SavedResult] = {}
    for f in sorted(glob.glob(str(Path(cache_dir) / f"a*_{model}_{prompt_version}*.json")), key=os.path.getmtime):
        d = json.load(open(f, encoding="utf-8"))
        key = d["submission_key"]["digest"]
        out[key] = SavedResult(key, int(re.match(r"a(\d+)_", os.path.basename(f)).group(1)), d,
                               datetime.fromtimestamp(os.path.getmtime(f)).strftime("%Y-%m-%d %H:%M"))
    return out
