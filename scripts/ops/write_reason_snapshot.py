#!/usr/bin/env python3
"""Write the operational reason counts to a JSON file for diffing.

The file is a snapshot of the scrape and broadcast by_reason objects that
health.py already computes. Thresholds are copied from settings, not hardcoded.

Output file: ./reason_snapshot.json (gitignored)

Usage:
    python scripts/ops/write_reason_snapshot.py
    python scripts/ops/write_reason_snapshot.py --output /path/to/snapshot.json
"""

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.core.config import settings


def serialize_reason_snapshot(failures: dict) -> dict:
    """Serialize the failures object with thresholds from settings.
    
    The file contains:
    - broadcast_failures: total, by_reason, threshold, alert
    - scrape_terminal_reasons: total, by_reason, threshold, alert
    - timestamp: ISO format
    """
    return {
        "broadcast_failures": {
            "total": failures.get("broadcast_failures", {}).get("total", 0),
            "by_reason": failures.get("broadcast_failures", {}).get("by_reason", {}),
            "threshold": settings.BROADCAST_FAILURE_ALERT_THRESHOLD,
            "alert": failures.get("broadcast_failures", {}).get("alert", False),
        },
        "scrape_terminal_reasons": {
            "total": failures.get("scrape_terminal_reasons", {}).get("total", 0),
            "by_reason": failures.get("scrape_terminal_reasons", {}).get("by_reason", {}),
            "threshold": settings.SCRAPE_REASON_ALERT_THRESHOLD,
            "alert": failures.get("scrape_terminal_reasons", {}).get("alert", False),
        },
        "timestamp": datetime.now(UTC).isoformat(),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", default="reason_snapshot.json", help="Output file path")
    parser.add_argument("--dry-run", action="store_true", help="Print to stdout instead of file")
    args = parser.parse_args(argv)

    from app.api.routers.health import _failure_summary
    
    failures = _failure_summary(datetime.now(UTC))
    snapshot = serialize_reason_snapshot(failures)

    if args.dry_run:
        print(json.dumps(snapshot, indent=2))
    else:
        output = Path(args.output)
        output.write_text(json.dumps(snapshot, indent=2))
        print(f"Written: {output}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
