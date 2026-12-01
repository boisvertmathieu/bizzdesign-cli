# /// script
# requires-python = ">=3.10"
# dependencies = [
#   "httpx>=0.27",
#   "click>=8.1",
#   "rich>=13",
#   "playwright>=1.45",
#   "keyring>=24",
# ]
# ///
"""Entry point of the `bzd` CLI bundled in the skill (a copy of src/bzdcli).

Run it with `bash scripts/bzd.sh ...`, which prepares the Python environment.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from bzdcli.cli import main  # noqa: E402

main(prog_name="bzd")
