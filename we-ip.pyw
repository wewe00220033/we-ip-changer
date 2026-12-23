"""Runs the program from the source folder without a console. Double-click opens the window."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from we_ip_changer.cli import main  # noqa: E402

raise SystemExit(main(sys.argv[1:] or ["gui"]))
