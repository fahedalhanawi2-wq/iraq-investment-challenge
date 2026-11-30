"""Lets `python -m iic` run straight from a download, with nothing installed.

The package itself lives in src/iic. This file only puts src/ on the import
path and hands over to it:

    python -m iic check
    python -m iic build
    python -m iic explain T03

After `pip install -e .` the same commands also work from any other folder.
"""

import sys
from pathlib import Path

_SRC = str(Path(__file__).resolve().parent / "src")
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)
if __name__ == "iic":
    # Imported by name from this folder: step aside so the real package takes the name.
    del sys.modules["iic"]

from iic.cli import main  # noqa: E402  (the package in src/, now first on the path)

if __name__ == "__main__":
    raise SystemExit(main())
