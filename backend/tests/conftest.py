"""Pytest bootstrap for the backend test tree.

Ensures the ``backend/`` directory is importable as ``src.*`` even when pytest
is launched with the console entry point from another cwd, and gives the JWT
settings a stable test secret before ``src.config`` is imported.
"""
import os
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

os.environ.setdefault(
    "JWT_SECRET", "test-secret-which-is-long-enough-for-validation-0123456789"
)
os.environ.setdefault("SEED_DEMO", "false")
