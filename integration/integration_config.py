"""Integration-layer configuration.

Deliberately thin: the ingestion engine already owns its own configuration
(`INGESTION_STATE_DIR`, `INGESTION_DOWNLOAD_DIR`, etc., read from
`ingestion_agent/.env`). This module does not invent a second config scheme -
it just resolves where the ingestion engine's *authoritative* state actually
lives, and fails loudly (not silently) if that location is misconfigured.

The ingestion engine's downloads database is the single source of truth for
PDF availability. This integrated workspace never copies it; it points at it.
See docs/INTEGRATION_ARCHITECTURE.md for why.
"""

from __future__ import annotations

from pathlib import Path

from ingestion_agent.download_settings import load_download_settings


def resolve_state_dir() -> Path:
    """Directory containing the ingestion engine's authoritative `downloads.db`.

    Configured via `INGESTION_STATE_DIR` in `ingestion_agent/.env` - point it
    at the real ingestion engine's `data/state` directory (wherever that
    standalone project actually lives on disk). Raises FileNotFoundError at
    call time, rather than returning a path that silently has no data, so a
    misconfiguration is caught before any submission is processed.
    """
    state_dir = load_download_settings().state_dir
    db_path = state_dir / "downloads.db"
    if not db_path.exists():
        raise FileNotFoundError(
            f"No downloads.db found at {db_path}. Set INGESTION_STATE_DIR in "
            f"ingestion_agent/.env to the ingestion engine's real data/state "
            f"directory (see ingestion_agent/.env.example for the variable; "
            f"this value is environment-specific and must not be hard-coded)."
        )
    return state_dir


def resolve_download_dir() -> Path:
    """Directory containing the ingestion engine's downloaded/converted files.

    Not read directly by the fetcher adapter (DownloadRecord.final_pdf_path
    is already an absolute path), but exposed for diagnostics and tests.
    """
    return load_download_settings().download_dir
