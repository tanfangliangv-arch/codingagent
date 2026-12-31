"""Allow running CodingAgent via `python -m codingagent`."""

from __future__ import annotations

import sys

from codingagent.cli import main

if __name__ == "__main__":
    sys.exit(main())
