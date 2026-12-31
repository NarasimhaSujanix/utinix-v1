"""Dev-only: measure the lane classifier against ``evals/golden/lane/cases.yaml`` (#658).

Runs each case N times through the same ``GatewayLaneClassifier`` the live API uses and prints
a markdown report with lane and ``as_of`` accuracy, overall and per lane. ``--gateway fake``
(default) scripts each case's expected reply into a ``FakeGateway`` — deterministic, no network.
``--gateway live`` is a placeholder for the Spark B nightly (#133 follow-up). ``--min-lane`` and
``--min-as-of`` fail the run below a threshold — the CI gate, once a baseline is set.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

import yaml

from utinix.api.wiring import GatewayLaneClassifier
from utinix.conduit.fakes import FakeCaller, FakeGateway
from utinix.cortex.fakes import FakeChatModel
from utinix.weave.api import Lane, LaneDecision

_REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CASES_PATH = _REPO_ROOT / "evals" / "golden" / "lane" / "cases.yaml"


@dataclass(frozen=True, slots=True)
class Case:
    id: str
    query: str
    expected_lane: Lane
    expected_as_of: str | None
    notes: str | None = None


@dataclass(frozen=True, slots=True)
class Row:
    case: Case
    got_lanes: tuple[Lane, ...]
    got_as_ofs: tuple[str | None, ...]

    @property
    def lane_hits(self) -> int:
        return sum(1 for got in self.got_lanes if got is self.case.expected_lane)

    @property
    def as_of_hits(self) -> int:
        return sum(1 for got in self.got_as_ofs if got == self.case.expected_as_of)


def load_cases(path: Path) -> tuple[Case, ...]:
    """Read the YAML cases file. Rejects an unknown lane rather than silently coercing."""
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    out: list[Case] = []
    for raw in doc["cases"]:
        out.append(
            Case(
                id=raw["id"],
                query=raw["query"],
                expected_lane=Lane(raw["expected_lane"]),
                expected_as_of=raw.get("expected_as_of"),
                notes=raw.get("notes"),
            )
        )
    return tuple(out)


def _reply_for(case: Case) -> str:
    """One JSON reply the ``FakeGateway`` returns for this case. Shape matches ``_LANE_SCHEMA``."""
    return json.dumps({"lane": case.expected_lane.value, "as_of": case.expected_as_of})


async def run_case(case: Case, *, classifier: GatewayLaneClassifier, n: int) -> Row:
    lanes: list[Lane] = []
    as_ofs: list[str | None] = []
    for _ in range(n):
        decision: LaneDecision = await classifier.classify(case.query)
        lanes.append(decision.lane)
        as_ofs.append(decision.as_of)
    return Row(case=case, got_lanes=tuple(lanes), got_as_ofs=tuple(as_ofs))


def scripted_fake(cases: Sequence[Case], n: int) -> GatewayLaneClassifier:
    """A ``GatewayLaneClassifier`` backed by a ``FakeGateway`` scripted to each case's expected
    reply, repeated ``n`` times in case order. The real prompt is used; the gateway is the
    only stub. One call to ``classify`` consumes one scripted reply."""
    script: list[str] = []
    for case in cases:
        script.extend([_reply_for(case)] * n)
    return GatewayLaneClassifier(
        gateway=FakeGateway(model=FakeChatModel(script=script)),
        caller=FakeCaller(user_id="lane-eval"),
    )


async def _run_all(classifier: GatewayLaneClassifier, cases: Sequence[Case], n: int) -> list[Row]:
    rows: list[Row] = []
    for case in cases:
        rows.append(await run_case(case, classifier=classifier, n=n))
    return rows


def render_report(rows: Sequence[Row], *, n: int) -> str:
    """One-table markdown report with overall and per-lane accuracy."""
    total_lane = sum(row.lane_hits for row in rows)
    total_as_of = sum(row.as_of_hits for row in rows)
    runs = max(len(rows) * n, 1)

    per_lane: dict[Lane, dict[str, int]] = defaultdict(
        lambda: {"runs": 0, "lane_hits": 0, "as_of_hits": 0}
    )
    for row in rows:
        bucket = per_lane[row.case.expected_lane]
        bucket["runs"] += len(row.got_lanes)
        bucket["lane_hits"] += row.lane_hits
        bucket["as_of_hits"] += row.as_of_hits

    lines: list[str] = []
    lines.append(f"# Lane eval — {len(rows)} cases, {n} runs each")
    lines.append("")
    lines.append(f"Overall lane accuracy : {total_lane}/{runs} ({_pct(total_lane, runs)}%)")
    lines.append(f"Overall as_of accuracy: {total_as_of}/{runs} ({_pct(total_as_of, runs)}%)")
    lines.append("")
    lines.append("| Lane | Runs | Lane hits | Lane acc | as_of hits | as_of acc |")
    lines.append("|---|---:|---:|---:|---:|---:|")
    for lane in sorted(per_lane, key=lambda lane: lane.value):
        bucket = per_lane[lane]
        lines.append(
            f"| {lane.value} | {bucket['runs']} | {bucket['lane_hits']} | "
            f"{_pct(bucket['lane_hits'], bucket['runs'])}% | {bucket['as_of_hits']} | "
            f"{_pct(bucket['as_of_hits'], bucket['runs'])}% |"
        )
    lines.append("")
    misses = [row for row in rows if row.lane_hits < len(row.got_lanes)]
    if misses:
        lines.append("## Lane misses")
        lines.append("")
        lines.append("| id | expected | got | notes |")
        lines.append("|---|---|---|---|")
        for row in misses:
            got = ", ".join(sorted({got.value for got in row.got_lanes}))
            notes = row.case.notes or ""
            lines.append(f"| {row.case.id} | {row.case.expected_lane.value} | {got} | {notes} |")
        lines.append("")
    return "\n".join(lines)


def _pct(num: int, den: int) -> int:
    return round(100 * num / den) if den else 0


def summary(rows: Sequence[Row], *, n: int) -> Mapping[str, float]:
    runs = max(len(rows) * n, 1)
    return {
        "cases": float(len(rows)),
        "runs": float(runs),
        "lane_accuracy": _pct(sum(row.lane_hits for row in rows), runs) / 100,
        "as_of_accuracy": _pct(sum(row.as_of_hits for row in rows), runs) / 100,
    }


def parse_args(argv: Iterable[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Measure lane classifier accuracy (#658).")
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES_PATH, help="cases.yaml path")
    parser.add_argument("--n", type=int, default=3, help="runs per case (default 3)")
    parser.add_argument(
        "--gateway",
        choices=("fake", "live"),
        default="fake",
        help="fake: scripted FakeGateway; live: not yet wired, placeholder for #658 nightly",
    )
    parser.add_argument("--min-lane", type=int, default=None, help="fail below N% lane accuracy")
    parser.add_argument("--min-as-of", type=int, default=None, help="fail below N% as_of accuracy")
    return parser.parse_args(list(argv) if argv is not None else None)


async def _main(args: argparse.Namespace) -> int:
    cases = load_cases(args.cases)
    if args.gateway == "live":
        # sys.stdout/stderr.write keeps the AGENTS.md ban on `print` intact — matches
        # retrieval_recall.py and lens_ocr_replay.py under the same scripts/ folder.
        sys.stderr.write("live gateway wiring lands with the Spark B nightly (#658 follow-up).\n")
        return 2
    classifier = scripted_fake(cases, args.n)
    rows = await _run_all(classifier, cases, args.n)
    sys.stdout.write(render_report(rows, n=args.n) + "\n")
    summary_row = summary(rows, n=args.n)
    if args.min_lane is not None and summary_row["lane_accuracy"] * 100 < args.min_lane:
        sys.stderr.write(
            f"lane accuracy {summary_row['lane_accuracy'] * 100:.0f}% below {args.min_lane}%\n"
        )
        return 1
    if args.min_as_of is not None and summary_row["as_of_accuracy"] * 100 < args.min_as_of:
        sys.stderr.write(
            f"as_of accuracy {summary_row['as_of_accuracy'] * 100:.0f}% below {args.min_as_of}%\n"
        )
        return 1
    return 0


def main(argv: Iterable[str] | None = None) -> int:
    return asyncio.run(_main(parse_args(argv)))


if __name__ == "__main__":
    sys.exit(main())
