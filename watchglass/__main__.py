"""Allow `python3 -m watchglass` invocation."""

from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())
