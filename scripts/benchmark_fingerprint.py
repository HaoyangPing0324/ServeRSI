"""Hash the effective benchmark inputs on the machine where they are used."""
import argparse
import hashlib
import json
from pathlib import Path


def fingerprint(items):
    hashes = {}
    for item in items:
        label, separator, filename = item.partition("=")
        if not separator or not label or not filename or label in hashes:
            raise ValueError(f"expected a unique name=path: {item}")
        with Path(filename).open("rb") as stream:
            hashes[label] = hashlib.file_digest(stream, "sha256").hexdigest()
    return hashes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs", metavar="NAME=FILE", nargs="+")
    parser.add_argument("--check", type=Path, help="compare with an earlier JSON fingerprint")
    args = parser.parse_args()
    try:
        current = fingerprint(args.inputs)
        if args.check:
            expected = json.loads(args.check.read_text(encoding="utf-8"))
            if not isinstance(expected, dict):
                raise ValueError("expected a JSON object in the baseline fingerprint")
            changed = sorted(k for k in current.keys() | expected.keys()
                             if k not in current or k not in expected or current[k] != expected[k])
            if changed:
                raise ValueError("benchmark inputs differ: " + ", ".join(changed))
        print(json.dumps(current, sort_keys=True))
    except (OSError, ValueError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
