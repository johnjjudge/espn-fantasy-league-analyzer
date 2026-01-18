"""Module entry point.

Allows running:
    python -m ffdata <command>
"""

from .cli import main


if __name__ == "__main__":
    raise SystemExit(main())
