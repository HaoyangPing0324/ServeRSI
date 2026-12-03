"""Run one fresh EvalScope accuracy evaluation and admit only complete, passing reports."""
import argparse
from decimal import Decimal, InvalidOperation
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def fraction(value):
    result = Decimal(str(value))
    if not result.is_finite() or not 0 <= result <= 1:
        raise ValueError("accuracy values must be fractions from 0 to 1")
    return result


def evaluate_report(report, model, dataset, expected):
    if report["model_name"] != model or report["dataset_name"] != dataset:
        raise ValueError("EvalScope report model or dataset differs from the requested evaluation")
    summary = report.get("execution_summary")
    if summary is not None and (summary["incomplete"] or summary["errored"] != 0
                                or summary["requested"] != expected or summary["succeeded"] != expected):
        raise ValueError("incomplete EvalScope execution")
    version = report.get("schema_version", 1)
    if version == 2:
        identity = report["primary_metric_identity"]
        if not identity or identity["name"] not in ("acc", "accuracy") or identity["aggregation"] != "mean":
            raise ValueError("primary metric is not mean accuracy")
        matches = [m for m in report["metrics"] if m["identity"] == identity]
    elif version == 1:
        matches = [m for m in report["metrics"] if m["name"] in ("mean_acc", "acc", "accuracy", "mean_accuracy")]
    else:
        raise ValueError(f"unsupported EvalScope report schema {version}")
    if len(matches) != 1 or matches[0]["num"] != expected:
        raise ValueError(f"expected exactly one accuracy metric covering {expected} examples")
    return fraction(matches[0]["score"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("model", "api-url", "dataset", "output"):
        parser.add_argument("--" + name, required=True)
    parser.add_argument("--expected", required=True, type=int)
    parser.add_argument("--baseline-file", type=Path, required=True)
    parser.add_argument("--mode", choices=("baseline","compare"), default="compare")
    parser.add_argument("--protocol", default="default")
    parser.add_argument("--max-drop", default="0.02")
    parser.add_argument("--dataset-dir", default="")
    parser.add_argument("--local-path", default="")
    parser.add_argument("--batch-size", type=int, default=16)
    args = parser.parse_args()
    parent = Path(args.output)
    parent.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="accuracy-", dir=parent)).resolve()
    decision = dict(model=args.model, dataset=args.dataset, expected=args.expected, passed=False)
    print(f"Accuracy evaluation: {work}", flush=True)
    try:
        drop = fraction(args.max_drop)
        identity = dict(model=args.model, dataset=args.dataset, expected=args.expected,
                        protocol=args.protocol, batch_size=args.batch_size, local_path=args.local_path)
        baseline_file = args.baseline_file
        decision.update(mode=args.mode, baseline_file=str(baseline_file), max_drop=float(drop))
        if args.mode == "baseline":
            if baseline_file.exists():
                raise ValueError("official baseline already exists; use comparison mode")
        else:
            if not baseline_file.is_file():
                raise ValueError("missing official baseline; establish it on the official configuration first")
            record = json.loads(baseline_file.read_text())
            if record["identity"] != identity or fraction(record["max_drop"]) != drop:
                raise ValueError("baseline evaluation protocol or frozen tolerance differs")
            baseline = fraction(record["score"])
            threshold = baseline - drop
            decision.update(baseline=float(baseline), threshold=float(threshold))
        if min(args.expected, args.batch_size) < 1:
            raise ValueError("expected count and batch size must be positive")
        cmd = ["evalscope", "eval", "--model", args.model, "--api-url", args.api_url,
               "--api-key", os.environ.get("ACCURACY_API_KEY", "EMPTY"), "--eval-type", "openai_api",
               "--eval-batch-size", str(args.batch_size), "--datasets", args.dataset, "--work-dir", str(work)]
        if args.dataset_dir:
            cmd.extend(["--dataset-dir", args.dataset_dir])
        if args.local_path:
            cmd.extend(["--dataset-args", json.dumps({args.dataset: {"local_path": args.local_path}})])
        with (work / "evalscope.log").open("w") as log:
            status = subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT).returncode
        if status:
            raise ValueError(f"EvalScope exited {status}; see evalscope.log")
        reports = [p for p in work.rglob("*.json") if "reports" in p.relative_to(work).parts[:-1]
                   and p.stem == args.dataset]
        if len(reports) != 1:
            raise ValueError("expected one fresh dataset report under reports/")
        decision["report"] = str(reports[0].relative_to(work))
        report = json.loads(reports[0].read_text(), parse_float=Decimal)
        score = evaluate_report(report, args.model, args.dataset, args.expected)
        decision["score"] = float(score)
        if args.mode == "baseline":
            record = dict(identity=identity, score=str(score), max_drop=str(drop),
                          report=os.path.relpath(reports[0], baseline_file.parent))
            baseline_file.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=baseline_file.parent, mode="w", delete=False) as tmp:
                name = tmp.name
                json.dump(record, tmp)
            try:
                os.link(name, baseline_file)  # Publish complete data without overwriting another run.
            finally:
                os.unlink(name)
        else:
            decision["drop_points"] = float(100 * (baseline - score))
            if score < threshold:
                raise ValueError(f"accuracy {score} is below baseline {baseline} minus {drop}")
        decision["passed"] = True
    except (ValueError, InvalidOperation, TypeError, KeyError, OSError) as exc:
        decision["error"] = str(exc)
    (work / "decision.json").write_text(json.dumps(decision, indent=2) + "\n")
    print(json.dumps(decision, ensure_ascii=False), flush=True)
    return 0 if decision["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
