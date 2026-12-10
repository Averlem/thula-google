"""Character counts of docs/submission.md's fields against the portal's limits. Exit 1 if a field is over.

Each field is a '## <name> (limit N)' heading followed by one ```text block.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

DOC = Path(__file__).resolve().parents[1] / "docs" / "submission.md"
FIELD = re.compile(r"^## (?P<name>.+?) \(limit (?P<limit>\d+)\)\n+```text\n(?P<body>.*?)\n```", re.M | re.S)


def main() -> int:
    over = 0
    fields = list(FIELD.finditer(DOC.read_text(encoding="utf-8")))
    for m in fields:
        n, limit = len(m["body"]), int(m["limit"])
        flag = "OVER" if n > limit else "ok"
        over += n > limit
        todo = " (has [confirm])" if "[confirm" in m["body"] else ""
        print(f"{flag:4}  {n:5} / {limit:<5} {m['name']}{todo}")
    print(f"{len(fields)} fields, {over} over the limit")
    return 1 if over else 0


if __name__ == "__main__":
    sys.exit(main())
