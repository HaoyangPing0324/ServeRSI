"""Freeze Uni3Sim v9 CPU predictions, then attach held-out benchmark observations."""
import argparse
import hashlib
import json
import math
import os
import re
from pathlib import Path
from itertools import combinations
import sqlite3
from statistics import median
import subprocess
import sys

from compare_tuning_benchmarks import validate

METRICS = {"output_token_throughput_per_s": "higher", "mean_ttft_ms": "lower",
           "mean_tpot_ms": "lower"}


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def positive(value):
    if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
        raise ValueError(f"expected positive finite measurement, got {value!r}")
    return value


def connect(path):
    db = sqlite3.connect(path, timeout=30)
    db.execute("""CREATE TABLE IF NOT EXISTS studies (
        study TEXT PRIMARY KEY, identity TEXT NOT NULL, forecast TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS observations (
        study TEXT, candidate TEXT, scope TEXT NOT NULL, mechanism TEXT NOT NULL,
        residual REAL NOT NULL, evidence TEXT NOT NULL, PRIMARY KEY(study,candidate))""")
    db.execute("""CREATE TABLE IF NOT EXISTS tuning_rounds (
        task TEXT NOT NULL, iteration INTEGER NOT NULL, study TEXT NOT NULL UNIQUE,
        outcome TEXT, PRIMARY KEY(task,iteration))""")
    return db


def predicted_value(metrics, metric):
    if metric == "output_token_throughput_per_s":
        return positive(metrics[metric])
    field = {"mean_ttft_ms": "ttft_s", "mean_tpot_ms": "tpot_s"}[metric]
    values = [row[field] for row in metrics["requests"].values()]
    if not values or None in values:
        raise ValueError(f"incomplete request-level {field}")
    return positive(1000 * sum(values) / len(values))


def check_pool(db, plan, scope):
    task = plan["task"]
    iteration = plan["iteration"]
    if not isinstance(task, str) or not task.strip() or type(iteration) is not int or iteration < 1:
        raise ValueError("supply a task ID and a positive integer iteration")
    versions = plan["versions"]
    if set(versions) != set(plan["mechanisms"]) or len(versions) != 6:
        raise ValueError("a tuning round requires six distinct candidates with frozen versions")
    if not all(isinstance(v, str) and re.fullmatch(r"[0-9a-f]{64}", v) for v in versions.values()):
        raise ValueError("versions must be SHA-256 digests of the candidate configurations and code")
    if len(set(versions.values())) != 6:
        raise ValueError("candidate versions must be distinct")

    previous = db.execute("""SELECT r.iteration,r.outcome,s.forecast FROM tuning_rounds r
        JOIN studies s USING(study) WHERE r.task=? ORDER BY r.iteration DESC""", (task,)).fetchall()
    if iteration != len(previous) + 1:
        raise ValueError("round already frozen or not the next round for this task")
    if previous:
        _, outcome, forecast = previous[0]
        if not outcome:
            raise ValueError("finish the previous round's real validation before starting the next")
        prior = json.loads(forecast)
        if prior["scope"] != scope:
            raise ValueError("task or ranking conditions changed; start a separate task")
        carry = set(prior["carry"])
        prior_rows = prior["candidates"]
        history = [json.loads(blob)["versions"] for _, _, blob in previous]
        seen = {key for versions_in_round in history for key in versions_in_round}
        if set(versions) & seen != carry:
            raise ValueError("use exactly the two reserves and four previously unseen candidate IDs")
        seen_versions = {v for versions_in_round in history for v in versions_in_round.values()}
        for key, version in versions.items():
            if key in carry:
                if version != prior["versions"][key] or plan["mechanisms"][key] != prior_rows[key]["mechanism"]:
                    raise ValueError("carried candidates must retain their frozen versions and mechanisms")
            elif version in seen_versions:
                raise ValueError("new candidates must have previously unseen versions")


def select_round(db, study, plan, rows, ranking, scope):
    check_pool(db, plan, scope)
    if len(ranking) != 6:
        missing = sorted(set(rows) - set(ranking))
        raise ValueError(f"cannot rank all six candidates; missing forecasts: {missing}")
    task, iteration = plan["task"], plan["iteration"]
    db.execute("INSERT INTO tuning_rounds(task,iteration,study) VALUES(?,?,?)", (task,iteration,study))
    for key, row in rows.items():
        row["shortlist"] = key in ranking[:3]
    return {"task": task, "iteration": iteration, "top3": ranking[:3],
            "benchmark": ranking[0], "carry": ranking[1:3], "versions": plan["versions"]}


def prediction_scope(plan, revision):
    return json.dumps([plan["hardware_id"], plan["framework"], plan["topology"],
                       plan["conditions"], plan["metric"], revision], sort_keys=True)


def freeze(db, study, plan, summary, identity):
    if summary["mode"] != "cpu_run" or summary["version"] != 9:
        raise ValueError("expected Uni3Sim v9 CPU execution")
    metric = plan["metric"]
    direction = METRICS[metric]
    conditions = plan["conditions"]
    if not all(conditions.get(k) for k in ("model", "resource_budget", "measurement", "workload")):
        raise ValueError("incomplete benchmark conditions")
    scope = prediction_scope(plan, identity["revision"])
    rows = {}
    for cell in summary["cells"]:
        key = cell["cell_id"]
        mechanism = plan["mechanisms"][key]
        if not isinstance(mechanism, str) or not mechanism.strip() or key in rows:
            raise ValueError("invalid mechanism or duplicate cell")
        row = rows[key] = {"mechanism": mechanism, "status": cell["status"]}
        if cell["status"] != "success":
            continue
        result = read(cell["output"])
        provenance = result["execution_provenance"]
        status = provenance["performance_timing_status"]
        if set(provenance["loaded_hardware_ids"]) != {plan["hardware_id"]}:
            row["status"] = "hardware_mismatch"
            continue
        if status != "projected_by_midlayer" or result["main_chain_status"]["status"] != "executed":
            row["status"] = status
            continue
        try:
            raw = predicted_value(result["metrics"], metric)
        except (ValueError, KeyError, TypeError):
            row["status"] = "metric_unavailable"
            continue
        history = [r for r, in db.execute(
            "SELECT residual FROM observations WHERE scope=? AND mechanism=?", (scope, mechanism))]
        logs = sorted(history)
        shift = median(logs) if logs else 0
        row.update(status="projected", raw=raw, estimate=raw * math.exp(shift),
                   history=len(logs), result_sha256=digest(cell["output"]))
        # Empirical envelope of prior comparable observations, not a confidence interval.
        if len(logs) >= 3:
            row.update(low=raw * math.exp(logs[0]), high=raw * math.exp(logs[-1]))
    if set(rows) != set(plan["mechanisms"]):
        raise ValueError("manifest cells do not match candidate plan")
    calibrated = [r for r in rows.values() if "low" in r]
    for row in rows.values():
        row["shortlist"] = True
        if "low" in row:
            if direction == "higher":
                row["shortlist"] = row["high"] >= max(r["low"] for r in calibrated)
            else:
                row["shortlist"] = row["low"] <= min(r["high"] for r in calibrated)
    ranking = sorted((key for key, row in rows.items() if "estimate" in row),
                     key=lambda key: ((-1 if direction == "higher" else 1) * rows[key]["estimate"], key))
    report = {"ranking": ranking, "study": study, "scope": scope, "conditions": conditions, "metric": metric,
              "candidates": rows}
    if "task" in plan or "iteration" in plan:
        report.update(select_round(db, study, plan, rows, ranking, scope))
    db.execute("INSERT INTO studies VALUES(?,?,?)", (study, json.dumps(identity, sort_keys=True),
                                                     json.dumps(report)))
    return report


def predict(db, args):
    root = args.repo.resolve()
    head = subprocess.check_output(["git", "-C", str(root), "rev-parse", "HEAD"], text=True).strip()
    plan = read(args.plan)
    if args.tuning_round and not {"task", "iteration", "versions"} <= plan.keys():
        raise ValueError("tuning rounds require task, iteration and versions in the plan")
    manifest = args.manifest.resolve()
    identity = {"revision": head, "manifest": digest(manifest), "plan": digest(args.plan)}
    db.execute("BEGIN IMMEDIATE")
    prior = db.execute("SELECT identity,forecast FROM studies WHERE study=?", (args.study,)).fetchone()
    if prior:
        if json.loads(prior[0]) != identity:
            raise ValueError("frozen study differs; use a new version ID")
        return json.loads(prior[1])
    if "task" in plan or "iteration" in plan:
        check_pool(db, plan, prediction_scope(plan, head))
    # Release the history lock while the simulator runs. Each attempt owns its run directory.
    db.commit()
    run_dir = args.run_dir.resolve()
    if (root / "experiment_logs").resolve() not in run_dir.parents:
        raise ValueError("use a new run directory under the simulator checkout experiment_logs/")
    run_dir.mkdir(parents=True, exist_ok=False)
    env = os.environ.copy()
    env["PATH"] = str(Path(args.python).absolute().parent) + os.pathsep + env.get("PATH", "")
    proc = subprocess.run([args.python, str(root / "scripts/experiments/run_serving_experiments.py"),
                           "--manifest", str(manifest), "--run-dir", str(run_dir), "--cpu-run"],
                          cwd=root, env=env, stdout=sys.stderr)
    summary_path = run_dir / "run_summary.json"
    if not summary_path.is_file():
        raise ValueError(f"no simulation summary (exit {proc.returncode}); see {run_dir}")
    summary = read(summary_path)
    if summary["manifest_sha256"] != identity["manifest"] or digest(manifest) != identity["manifest"]:
        raise ValueError("manifest changed during simulation")
    db.execute("BEGIN IMMEDIATE")
    prior = db.execute("SELECT identity,forecast FROM studies WHERE study=?", (args.study,)).fetchone()
    if prior:
        if json.loads(prior[0]) != identity:
            raise ValueError("concurrent prediction froze a different study version")
        return json.loads(prior[1])
    return freeze(db, args.study, plan, summary, identity)


def observe(db, args):
    db.execute("BEGIN IMMEDIATE")
    item = db.execute("SELECT forecast FROM studies WHERE study=?", (args.study,)).fetchone()
    if not item:
        raise ValueError("no frozen forecast")
    report = json.loads(item[0])
    observed = read(args.benchmark)
    conditions, runs = validate(observed)
    if conditions != report["conditions"] or observed.get("variant") != args.candidate:
        raise ValueError("candidate or benchmark conditions differ from frozen prediction")
    if "benchmark" in report and args.candidate != report["benchmark"]:
        raise ValueError("only the frozen simulation winner receives an end-to-end benchmark")
    row = report["candidates"][args.candidate]
    if row["status"] != "projected":
        raise ValueError("unsupported forecasts cannot calibrate estimates")
    actual = median(positive(run["metrics"][report["metric"]]) for run in runs)
    sha = digest(args.benchmark)
    prior = db.execute("SELECT evidence FROM observations WHERE study=? AND candidate=?",
                       (args.study, args.candidate)).fetchone()
    if not prior and "iteration" in report and db.execute(
            "SELECT outcome FROM tuning_rounds WHERE study=?", (args.study,)).fetchone()[0]:
        raise ValueError("cannot add observations to a closed round")
    if prior and sha != prior[0]:
        raise ValueError("conflicting feedback for this candidate")
    residual = math.log(actual / row["raw"])
    db.execute("INSERT OR IGNORE INTO observations VALUES(?,?,?,?,?,?)",
               (args.study, args.candidate, report["scope"], row["mechanism"], residual, sha))
    return {"candidate": args.candidate, "raw": row["raw"], "estimate": row["estimate"],
            "actual": actual, "log_residual": residual}


def finish(db, args):
    """Seal a measured decision or a documented failed validation; replay is idempotent."""
    db.execute("BEGIN IMMEDIATE")
    row = db.execute("""SELECT s.forecast,r.outcome FROM tuning_rounds r
        JOIN studies s USING(study) WHERE r.study=?""", (args.study,)).fetchone()
    if not row:
        raise ValueError("no frozen tuning round")
    report = json.loads(row[0])
    winner = report["benchmark"]
    if args.candidate != winner:
        raise ValueError("decision must refer to the simulated winner")
    evidence = digest(args.evidence)
    measured = db.execute("SELECT evidence FROM observations WHERE study=? AND candidate=?",
                          (args.study, winner)).fetchone()
    if not measured and args.verdict != "validation_failed":
        raise ValueError("record the comparable end-to-end observation first")
    outcome = {"candidate": winner, "verdict": args.verdict, "evidence_sha256": evidence,
               "benchmark_sha256": measured[0] if measured else None, "carry": report["carry"]}
    if row[1] and json.loads(row[1]) != outcome:
        raise ValueError("conflicting decision for a closed round")
    db.execute("UPDATE tuning_rounds SET outcome=? WHERE study=?", (json.dumps(outcome), args.study))
    return outcome


def audit(db, args):
    item = db.execute("SELECT forecast FROM studies WHERE study=?", (args.study,)).fetchone()
    if not item:
        raise ValueError("no frozen forecast")
    report = json.loads(item[0])
    measured = {}
    for key, residual in db.execute("SELECT candidate,residual FROM observations WHERE study=?",
                                    (args.study,)):
        row = report["candidates"][key]
        measured[key] = row["raw"] * math.exp(residual)
    resolved = 0
    concordant = 0
    for a, b in combinations(measured, 2):
        predicted_gap = report["candidates"][a]["estimate"] - report["candidates"][b]["estimate"]
        actual_gap = measured[a] - measured[b]
        if actual_gap and predicted_gap:
            resolved += 1
            concordant += int(actual_gap * predicted_gap > 0)
    choose = max if METRICS[report["metric"]] == "higher" else min
    best = [key for key, value in measured.items() if value == choose(measured.values())]
    result = {"observed_candidates": len(measured), "all_candidates": len(report["candidates"]),
            "comparable_pairs": resolved, "concordant_pairs": concordant, "best_observed": best,
            "best_observed_shortlisted": any(report["candidates"][k]["shortlist"] for k in best)
            if best else None}
    if "iteration" in report:
        outcome = db.execute("SELECT outcome FROM tuning_rounds WHERE study=?", (args.study,)).fetchone()[0]
        result.update(benchmark=report["benchmark"], carry=report["carry"],
                      outcome=json.loads(outcome) if outcome else None)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--study", required=True)
    subs = parser.add_subparsers(dest="command", required=True)
    p = subs.add_parser("predict")
    for flag in ("repo", "manifest", "run-dir", "plan"):
        p.add_argument("--" + flag, type=Path, required=True)
    p.add_argument("--tuning-round", action="store_true", help="require a six-candidate tuning plan")
    p.add_argument("--python", default=sys.executable)
    o = subs.add_parser("observe")
    o.add_argument("--candidate", required=True)
    o.add_argument("--benchmark", type=Path, required=True)
    f = subs.add_parser("finish")
    f.add_argument("--candidate", required=True)
    f.add_argument("--verdict", choices=("accepted", "rejected", "validation_failed"), required=True)
    f.add_argument("--evidence", type=Path, required=True)
    subs.add_parser("audit")
    args = parser.parse_args()
    try:
        with connect(args.db) as db:
            result = {"predict": predict, "observe": observe, "finish": finish, "audit": audit}[args.command](db, args)
        print(json.dumps(result, indent=2, ensure_ascii=False))
    except (ValueError, KeyError, OSError, sqlite3.Error, subprocess.SubprocessError) as exc:
        parser.exit(1, f"prediction: {exc}\n")


if __name__ == "__main__":
    main()
