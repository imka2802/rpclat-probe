"""Command line entry point for rpclat."""

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import store
from .probe import DEFAULT_METHOD, DEFAULT_TIMEOUT, block_lag, load_endpoints, probe_endpoint


def build_parser():
    parser = argparse.ArgumentParser(
        prog="rpclat",
        description="Measure JSON-RPC latency and block freshness across endpoints.",
    )
    parser.add_argument("endpoints", type=Path, help="file with one endpoint per line")
    parser.add_argument("--samples", type=int, default=5, help="attempts per endpoint")
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT, help="request timeout in seconds")
    parser.add_argument("--method", default=DEFAULT_METHOD, help="JSON-RPC method to call")
    parser.add_argument("--db", type=Path, help="sqlite file for run history")
    parser.add_argument("--json", action="store_true", help="emit machine readable output")
    return parser


def format_table(reports, lag):
    header = f"{'endpoint':<24}{'ok':>4}{'err':>4}{'median':>10}{'p95':>10}{'head':>10}{'lag':>5}"
    lines = [header, "-" * len(header)]
    for report in reports:
        median = "-" if report.median_latency is None else f"{report.median_latency:.1f}ms"
        p95 = "-" if report.p95_latency is None else f"{report.p95_latency:.1f}ms"
        head = "-" if report.head_block is None else str(report.head_block)
        behind = lag.get(report.label)
        lag_text = "-" if behind is None else str(behind)
        lines.append(
            f"{report.label[:24]:<24}{report.ok_count:>4}{report.error_count:>4}"
            f"{median:>10}{p95:>10}{head:>10}{lag_text:>5}"
        )
    return "\n".join(lines)


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.samples < 1:
        parser.error("--samples must be at least 1")
    try:
        endpoints = load_endpoints(args.endpoints)
    except (OSError, ValueError) as exc:
        print(f"rpclat: {exc}", file=sys.stderr)
        return 2
    reports = [probe_endpoint(e, args.samples, args.timeout, args.method) for e in endpoints]
    lag = block_lag(reports)
    if args.db:
        recorded_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        connection = store.connect(args.db)
        try:
            store.record_run(connection, reports, recorded_at, args.method)
        finally:
            connection.close()
    if args.json:
        payload = {
            "method": args.method,
            "endpoints": [report.to_dict() for report in reports],
            "lag": lag,
        }
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        print(format_table(reports, lag))
    return 1 if any(report.ok_count == 0 for report in reports) else 0


if __name__ == "__main__":
    raise SystemExit(main())
