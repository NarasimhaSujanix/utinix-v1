"""Deploy gate: ``python -m utinix.cortex.budget deploy/cortex/catalogue.yaml``.

Exits non-zero if the catalogue is invalid or could take the box below its memory floor.
CI runs it on every change; the Forge chart is never installed from a catalogue that fails it.
"""

from __future__ import annotations

import sys

from utinix.cortex.catalogue import check_budget, load_catalogue
from utinix.cortex.errors import CatalogueError


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        sys.stderr.write("usage: python -m utinix.cortex.budget <catalogue.yaml>\n")
        return 2
    try:
        cat = load_catalogue(args[0], enforce_budget=False)
    except CatalogueError as exc:
        sys.stderr.write(f"FAIL {exc}\n")
        return 1
    report = check_budget(cat)
    b = cat.budget
    lines = [f"{'server':<16}{'model':<40}{'fraction':>9}{'limit GiB':>11}"]
    lines += [
        f"{n:<16}{s.model:<40}{s.gpu_memory_utilization:>9.3f}{s.memory_limit_gib:>11.1f}"
        for n, s in cat.production_servers.items()
    ]
    lines += [
        f"{'(' + n + ')':<16}{t.owner[:39]:<40}{t.gpu_fraction:>9.3f}{t.gib:>11.1f}"
        for n, t in b.tenants.items()
    ]
    lines.append(
        f"fractions {report.fraction_sum:.3f} / {b.max_fraction_sum}   "
        f"committed {report.committed_gib:.1f} GiB of {b.usable_gib}   "
        f"free worst case {report.free_gib:.1f} GiB (floor {b.floor_gib})"
    )
    candidates = {n: s for n, s in cat.servers.items() if s.candidate}
    if candidates:
        lines.append(
            "candidates (evaluation only, not in the budget; started by name if memory allows)"
        )
        lines += [
            f"  {n:<14}{s.model:<40}{s.gpu_memory_utilization:>9.3f}{s.memory_limit_gib:>11.1f}"
            for n, s in candidates.items()
        ]
    sys.stdout.write("\n".join(lines) + "\n")
    for problem in report.problems:
        sys.stderr.write(f"FAIL {problem}\n")
    if report.ok:
        sys.stdout.write("OK memory budget holds\n")
    return 0 if report.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
