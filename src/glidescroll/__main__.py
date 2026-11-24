"""Package execution entry point for `python -m glidescroll`."""

import sys

from glidescroll.main import main

if __name__ == "__main__":
    sys.exit(main())
