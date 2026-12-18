"""Put ``scripts/`` on sys.path for tests.

Tests run with ``python -I``, which leaves the current directory and the
script's own directory off sys.path, so the pipeline modules are added
explicitly. Import this module before importing anything from ``scripts/``.
"""

import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = PROJECT_DIR / "scripts"
FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))
