"""Pointer to the backend package, so the backend also starts from the project root.

The real code lives in ``backend/app``. With this file, ``python -m uvicorn app.main:app`` works from the
project root as well as from ``backend``; from ``backend`` this file is never loaded.
"""

import sys
from pathlib import Path

_BACKEND = Path(__file__).resolve().parent.parent / "backend"

if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

# Submodules (app.main, app.config, ...) are loaded from backend/app.
__path__ = [str(_BACKEND / "app")]
