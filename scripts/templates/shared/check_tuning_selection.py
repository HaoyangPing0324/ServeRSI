"""Check a frozen forecast against the task and deployed version before using GPUs."""
import argparse
import hashlib
import json
from pathlib import Path


def check(forecast, study, candidate, manifest, audit=False):
    held_out = forecast.get("selection", {}).get("settings", {}).get("audit_pool", False)
    if held_out != audit:
        raise ValueError("execution mode differs from the frozen audit setting")
    if forecast["study"] != study or (not audit and forecast["benchmark"] != candidate):
        raise ValueError("expected the frozen Top 1 candidate for the current study")
    if forecast["versions"][candidate] != hashlib.sha256(manifest.read_bytes()).hexdigest():
        raise ValueError("deployed version manifest differs from the frozen candidate")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("forecast", type=Path)
    parser.add_argument("study")
    parser.add_argument("candidate")
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--audit", action="store_true")
    args = parser.parse_args()
    try:
        check(json.loads(args.forecast.read_text(encoding="utf-8")), args.study, args.candidate, args.manifest, args.audit)
    except (KeyError, ValueError, TypeError, OSError) as exc:
        parser.exit(1, f"tuning selection: {exc}\n")
