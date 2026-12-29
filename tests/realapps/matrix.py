"""Print the per-app x per-tool matrix from a pytest junit XML.

Usage: python -m tests.realapps.matrix results.xml
"""

from __future__ import annotations

import re
import sys
import xml.etree.ElementTree as ET

_ID = re.compile(r"(test_\w+)\[(.+)\]$")


def main(path: str) -> int:
    """Print an app-by-tool result table from a JUnit XML file."""
    cells: dict[str, dict[str, str]] = {}

    for case in ET.parse(path).getroot().iter("testcase"):
        match = _ID.search(case.get("name", ""))

        if not match:
            continue

        tool, app = match.groups()

        if case.find("failure") is not None or case.find("error") is not None:
            status = "FAIL"
        elif case.find("skipped") is not None:
            status = "skip"
        else:
            status = "ok"

        cells.setdefault(tool, {})[app] = status

    apps = sorted({a for row in cells.values() for a in row})
    sys.stdout.write("| tool | " + " | ".join(apps) + " |\n|" + "---|" * (len(apps) + 1) + "\n")

    for tool in sorted(cells):
        sys.stdout.write(
            f"| {tool} | " + " | ".join(cells[tool].get(a, "-") for a in apps) + " |\n"
        )

    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
