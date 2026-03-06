"""Console entrypoint."""

from __future__ import annotations

import sys

from operate.cli import main


def main_entry() -> None:
    raise SystemExit(main(sys.argv[1:]))


if __name__ == "__main__":
    main_entry()
