"""Runtime configuration, loaded from environment variables (with a .env file if present).

Independent of any other project's config: this agent owns its own paths and defaults.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[2]

load_dotenv(PROJECT_ROOT / ".env")


@dataclass(frozen=True)
class Settings:
    source_workbook: Path
    output_dir: Path
    state_dir: Path
    own_platform_host: str


def load_settings() -> Settings:
    source = os.environ.get("INGESTION_SOURCE_WORKBOOK", "APPROVED ASS.xlsx")
    output = os.environ.get("INGESTION_OUTPUT_DIR", "data/output")
    state = os.environ.get("INGESTION_STATE_DIR", "data/state")
    own_host = os.environ.get("INGESTION_OWN_PLATFORM_HOST", "technoindia.talentfarm.ai")

    def resolve(p: str) -> Path:
        path = Path(p)
        return path if path.is_absolute() else (PROJECT_ROOT / path)

    return Settings(
        source_workbook=resolve(source),
        output_dir=resolve(output),
        state_dir=resolve(state),
        own_platform_host=own_host.lower(),
    )
