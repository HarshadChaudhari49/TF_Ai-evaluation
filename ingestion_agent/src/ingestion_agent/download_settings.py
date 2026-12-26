"""Stage 3 configuration. Reuses Stage 1's `load_settings()` read-only (for
`output_dir`/`state_dir`, so all three stages agree on where things live)
without modifying `settings.py` at all, then layers Stage-3-only config on top.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from .download.http_download import MAX_DOWNLOAD_BYTES
from .settings import PROJECT_ROOT, load_settings


@dataclass(frozen=True)
class DownloadSettings:
    output_dir: Path
    state_dir: Path
    download_dir: Path
    libreoffice_path: str | None
    max_download_bytes: int


def load_download_settings() -> DownloadSettings:
    base = load_settings()

    download_dir_env = os.environ.get("INGESTION_DOWNLOAD_DIR", "data/downloads")
    download_dir = Path(download_dir_env)
    if not download_dir.is_absolute():
        download_dir = PROJECT_ROOT / download_dir

    return DownloadSettings(
        output_dir=base.output_dir,
        state_dir=base.state_dir,
        download_dir=download_dir,
        libreoffice_path=os.environ.get("INGESTION_LIBREOFFICE_PATH"),
        max_download_bytes=int(os.environ.get("INGESTION_MAX_DOWNLOAD_BYTES", str(MAX_DOWNLOAD_BYTES))),
    )
