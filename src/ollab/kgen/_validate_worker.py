"""Child process for a time-limited validation.

``check_consistency(..., timeout_s=...)`` starts this module with
``python -m``. The request arrives as JSON on stdin and the report is written
to the file named by ``argv[1]``. The parent can then kill this process and its
Java children if the run does not finish in time.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from ollab.kgen.validate_owl import check_consistency


def main() -> None:
    request = json.loads(sys.stdin.read())
    catalog = request["catalog"]
    report = check_consistency(
        Path(request["path"]),
        request["turtle"],
        catalog=None if catalog is None else [Path(item) for item in catalog],
    )
    Path(sys.argv[1]).write_text(report.model_dump_json(), encoding="utf-8")


if __name__ == "__main__":
    main()
