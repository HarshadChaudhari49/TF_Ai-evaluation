"""Cost of the AI calls in dollars and rupees, from the price list in config/pricing.json."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from tf_eval.settings import CONFIG_DIR

PRICING_FILE = CONFIG_DIR / "pricing.json"


@dataclass(frozen=True)
class Pricing:
    usd_to_inr: float
    as_of: str
    note: str
    models: dict[str, dict]

    def usd(self, model: str, input_tokens: int, output_tokens: int) -> float:
        p = self.models.get(model)
        if p is None:
            raise KeyError(f"no price for model {model!r} in {PRICING_FILE.name}")
        return input_tokens / 1e6 * p["input_per_million_usd"] + output_tokens / 1e6 * p["output_per_million_usd"]

    def inr(self, usd: float) -> float:
        return usd * self.usd_to_inr


def load_pricing(path: Path = PRICING_FILE) -> Pricing:
    d = json.loads(Path(path).read_text(encoding="utf-8"))
    return Pricing(float(d["usd_to_inr"]), d["as_of"], d.get("usd_to_inr_note", ""), d["models"])
