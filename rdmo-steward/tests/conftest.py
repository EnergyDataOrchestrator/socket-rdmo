"""Pytest configuration for the EDO questionary TUI tests (FEAT-010 / CF1-014).

Mock tests run on any Python >= 3.10 with pytest — no RDMO needed (a fake
connection is dependency-injected).  Live tests (marker ``live``) need a real
RDMO instance; they are auto-skipped unless ``RDMO_APP`` points at one
(default: ../../../infrastructure/Servers/rdmo-app, i.e. the infra submodule).

The src layout is put on ``sys.path`` here so tests run from a plain checkout
without installing the package first.
"""

import sys
from pathlib import Path

PKG_ROOT = Path(__file__).resolve().parents[1]
SRC = PKG_ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

#: ``.../edo-fresh`` — the edo checkout root (this package is a submodule of it)
EDO_ROOT = Path(__file__).resolve().parents[4]
#: shared test fixtures, centralised at the edo root (see testing/README.md)
TESTING = EDO_ROOT / "testing"

#: Where a live RDMO instance lives (override via the environment variable).
RDMO_APP = (EDO_ROOT / "infrastructure" / "Servers"
            / "rdmo-app").resolve()
