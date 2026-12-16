"""Local entry point for the standalone reference price experiment."""

import os
from pathlib import Path

from .app import create_app


def create_lab():
    default_db = Path(__file__).resolve().parents[1] / "data" / "strategy-lab.sqlite3"
    return create_app(
        db_path=os.getenv("YXL_STRATEGY_LAB_DB") or default_db,
        token="",
        strategy_lab=True,
    )
