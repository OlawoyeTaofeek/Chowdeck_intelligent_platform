"""Print `make help` from the makefile's own annotations.

Lines like `target: deps ## description` become commands;
lines starting with `##@ Title` become section headings.

Written in Python (stdlib only) so `make help` works the same on
Linux, macOS and Windows without relying on grep/awk being installed.
"""

import re
import sys
from pathlib import Path

TARGET = re.compile(r"^([a-zA-Z0-9_-]+):.*?## (.*)$")


def main(makefile: str = "makefile") -> None:
    print("Usage: make <target> [VAR=value]")
    for line in Path(makefile).read_text(encoding="utf-8").splitlines():
        if line.startswith("##@"):
            print(f"\n{line[3:].strip()}")
        elif match := TARGET.match(line):
            print(f"  {match.group(1):<16} {match.group(2)}")


if __name__ == "__main__":
    main(*sys.argv[1:2])
