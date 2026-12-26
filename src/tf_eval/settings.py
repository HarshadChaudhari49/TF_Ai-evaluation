"""Project paths and environment settings."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(PROJECT_ROOT / ".env")

DATA_DIR = PROJECT_ROOT / "data"
INPUT_DIR = DATA_DIR / "input"
TEMP_DIR = DATA_DIR / "temp"
EVIDENCE_DIR = DATA_DIR / "evidence"
OUTPUT_DIR = DATA_DIR / "output"
LOG_DIR = DATA_DIR / "logs"
DB_DIR = DATA_DIR / "db"  # the results database lives apart from data/output, which only holds disposable exports
DB_PATH = Path(os.getenv("TF_EVAL_DB") or DB_DIR / "tf_eval.sqlite")
CONFIG_DIR = PROJECT_ROOT / "config"

PS_INDEX = INPUT_DIR / "Problem_Statement_Index.xlsx"
PS_DESCRIPTIONS = INPUT_DIR / "Problem_Statement_Descriptions.docx"

DEFAULT_INPUT = PROJECT_ROOT / os.getenv("INPUT_WORKBOOK", "data/input/Techno India - Mentor Dashboard.xlsx")

AI_MODEL = os.getenv("GEMINI_MODEL", "")
