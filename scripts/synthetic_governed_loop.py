"""Run the reproducible SYNTHETIC governed-loop proof on a fictional ticket."""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path)
    args = parser.parse_args()
    command = [sys.executable, "-m", "apps.personal.synthetic_demo"]
    if args.db is not None:
        command.extend(["--db", str(args.db)])
    return subprocess.call(command, cwd=ROOT)


if __name__ == "__main__":
    sys.exit(main())
