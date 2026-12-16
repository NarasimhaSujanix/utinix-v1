"""Print Prometheus target health from ``/api/v1/targets`` JSON on stdin (``make pulse-status``)."""

from __future__ import annotations

import json
import sys
from typing import Any, cast


def main() -> int:
    data = cast("dict[str, Any]", json.load(sys.stdin))
    targets = cast("list[dict[str, Any]]", data["data"]["activeTargets"])
    down = 0
    for t in targets:
        labels = cast("dict[str, str]", t["labels"])
        name = labels.get("server") or labels.get("component") or ""
        sys.stdout.write(f"{t['health']:8}{labels['job']:12}{name:14}{t['scrapeUrl']}\n")
        # forge-smoke's target is only up while a smoke run lingers; down is its normal state.
        down += t["health"] != "up" and labels["job"] != "utinix-bench"
    return 1 if down else 0


if __name__ == "__main__":
    raise SystemExit(main())
