"""Freeze performance estimates from the predict agent and score them against later measurements."""
import argparse
import hashlib
import json
import math
from datetime import datetime, timezone
import re
from pathlib import Path
from itertools import combinations
import sqlite3
from statistics import median

from compare_tuning_benchmarks import validate
from serving_selection import select

METRICS = {"output_token_throughput_per_s": "higher", "objective_index": "higher",
           **{f"{stat}_{latency}_ms": "lower" for stat in ("mean", "p50", "p95", "p99")
              for latency in ("ttft", "tpot")}}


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
    db.execute("""CREATE TABLE IF NOT EXISTS measured_limits (
        study TEXT PRIMARY KEY, values_json TEXT NOT NULL, passed INTEGER NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS observation_noise (
        study TEXT, candidate TEXT, repeats INTEGER NOT NULL, log_mad REAL NOT NULL,
        PRIMARY KEY(study,candidate))""")
    db.execute("""CREATE TABLE IF NOT EXISTS forecast_scores (
        study TEXT, candidate TEXT, metric TEXT, scope TEXT, mechanism TEXT, method TEXT,
        raw REAL, corrected REAL, actual REAL, PRIMARY KEY(study,candidate,metric))""")
    return db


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
        previous_settings = prior.get("selection", {}).get("settings", {})
        settings = plan.get("selection", {})
        for key, default in (("explore_rounds", []), ("latency_margin", 0), ("max_measured_latency_ms", {})):
            if previous_settings.get(key, default) != settings.get(key, default):
                raise ValueError(f"frozen task setting changed: {key}")
        for key in prior["carry"]:
            previous_design = prior["candidates"][key].get("design")
            if previous_design is not None and plan.get("designs", {}).get(key) != previous_design:
                raise ValueError("carried candidates must retain their frozen design")
        if prior["scope"] != scope:
            raise ValueError("task or ranking conditions changed; start a separate task")
        if set(prior.get("required_metrics", [])) != set(plan.get("required_metrics", [])):
            raise ValueError("required forecast metrics changed within the task")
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


def select_round(db, study, plan, rows, ranking, scope, selection=None):
    check_pool(db, plan, scope)
    if len(ranking) != 6:
        missing = sorted(set(rows) - set(ranking))
        raise ValueError(f"cannot rank all six candidates; missing forecasts: {missing}")
    task, iteration = plan["task"], plan["iteration"]
    db.execute("INSERT INTO tuning_rounds(task,iteration,study) VALUES(?,?,?)", (task,iteration,study))
    carry = selection["carry"] if selection else ranking[1:3]
    for key, row in rows.items():
        row["shortlist"] = key == ranking[0] or key in carry
    return {"task": task, "iteration": iteration, "top3": ranking[:3],
            "benchmark": ranking[0], "carry": carry, "versions": plan["versions"]}


def prediction_scope(plan, revision):
    return json.dumps([plan["hardware_id"], plan["framework"], plan["topology"],
                       plan["conditions"], plan["metric"], revision], sort_keys=True)


def load_probes(entries, folder, version):
    """Freeze versioned microbenchmarks or explicitly identified simulated replays."""
    if not isinstance(entries, list) or not version:
        raise ValueError("local_probes requires a list and a frozen candidate version")
    probes = []
    for entry in entries:
        relative = Path(entry["file"])
        path = (folder / relative).resolve()
        if relative.is_absolute() or not path.is_relative_to(folder.resolve()):
            raise ValueError("probe must be inside the forecast directory")
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != entry["sha256"]:
            raise ValueError("local probe digest mismatch")
        record = json.loads(data, object_pairs_hook=unique_keys)
        if record["version"] != version or record["correctness_passed"] is not True:
            raise ValueError("probe needs a matching version and successful correctness check")
        source = record.get("source", "measurement")
        if source not in ("measurement", "simulation"):
            raise ValueError("unknown local probe source")
        fields = ["kind", "conditions", "metric", "unit"]
        if source == "simulation":
            fields.append("timing_model")
        for field in fields:
            if not isinstance(record[field], str) or not record[field].strip():
                raise ValueError(f"missing probe {field}")
        for field in ("baseline", "candidate"):
            value = record[field]
            if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
                raise ValueError(f"invalid probe {field} value")
        probes.append({"file": str(relative), "sha256": entry["sha256"], "source": source, "record": record})
    return probes


def freeze(db, study, plan, estimates, identity, forecast_dir=None):
    metric = plan["metric"]
    direction = METRICS[metric]
    if "selection" in plan and (not isinstance(plan["selection"], dict) or
                                not isinstance(plan["selection"].get("max_mean_latency_ms", {}), dict)):
        raise ValueError("selection must be an object")
    conditions = plan["conditions"]
    if not all(isinstance(plan.get(k), str) and plan[k].strip() for k in ("framework", "hardware_id", "topology")):
        raise ValueError("supply hardware, framework and topology for the forecasts")
    if not all(conditions.get(k) for k in ("model", "resource_budget", "measurement", "workload")):
        raise ValueError("incomplete benchmark conditions")
    scope = prediction_scope(plan, identity["revision"])
    items = estimates["candidates"]
    if not isinstance(items, dict) or not items or set(items) != set(plan["mechanisms"]):
        raise ValueError("forecast candidates must match the plan")
    designs = plan.get("designs")
    if "designs" in plan and (not isinstance(designs, dict) or designs.keys() != items.keys()):
        raise ValueError("candidate designs must cover the frozen pool")
    required = plan.get("required_metrics", [])
    if not isinstance(required, list) or any(m not in METRICS for m in required):
        raise ValueError("unknown required forecast metric")
    guards = plan.get("selection", {}).get("max_mean_latency_ms", {})
    required_metrics = {metric, *required, *guards}
    rows = {}
    for key, item in items.items():
        mechanism = plan["mechanisms"][key]
        if not isinstance(mechanism, str) or not mechanism.strip():
            raise ValueError(f"missing mechanism for {key}")
        if "versions" in plan and item.get("version") != plan["versions"][key]:
            raise ValueError(f"agent forecast version differs from the plan for {key}")
        if item["confidence"] not in ("low", "medium", "high"):
            raise ValueError(f"invalid confidence for {key}")
        if not isinstance(item["rationale"], str) or not item["rationale"].strip():
            raise ValueError(f"missing evidence or assumptions in rationale for {key}")
        metrics = item["metrics"]
        if not isinstance(metrics, dict) or required_metrics - metrics.keys() or metrics.keys() - METRICS.keys():
            raise ValueError(f"missing or unknown forecast metrics for {key}")
        if "objective_index" in metrics and not conditions.get("objective_definition"):
            raise ValueError("objective_index requires a frozen objective_definition in benchmark conditions")
        for value in metrics.values():
            positive(value)
        raw = metrics[metric]
        row = rows[key] = dict(mechanism=mechanism, confidence=item["confidence"],
                               rationale=item["rationale"], scored_forecasts={})
        if designs is not None:
            design = designs[key]
            if not isinstance(design, dict) or not all(
                    isinstance(design.get(field), str) and design[field].strip()
                    for field in ("parent", "layout", "configuration", "framework", "operator")):
                raise ValueError(f"incomplete joint design for {key}")
            row["design"] = design
        if "probe_limit" in item:
            if not isinstance(item["probe_limit"], str) or not item["probe_limit"].strip():
                raise ValueError(f"missing probe limitation for {key}")
            row["probe_limit"] = item["probe_limit"]
        if "local_probes" in item:
            if forecast_dir is None:
                raise ValueError("local probes require a forecast directory")
            row["local_probes"] = load_probes(item["local_probes"], forecast_dir, plan.get("versions", {}).get(key))
        if "ranges" in item:
            ranges = item["ranges"]
            if not isinstance(ranges, dict) or ranges.keys() - metrics.keys():
                raise ValueError(f"forecast ranges must refer to estimated metrics for {key}")
            for name, bounds in ranges.items():
                if not isinstance(bounds, list) or len(bounds) != 2:
                    raise ValueError(f"expected two scenario bounds for {key}/{name}")
                low, high = map(positive, bounds)
                if not low <= metrics[name] <= high:
                    raise ValueError(f"forecast range must contain the raw estimate for {key}/{name}")
            row["ranges"] = ranges
        for name, aux_raw in metrics.items():
            if name == metric:
                continue
            metric_scope = prediction_scope(dict(plan, metric=name), identity["revision"])
            past = [math.log(actual / original) for actual, original in db.execute(
                "SELECT actual,raw FROM forecast_scores WHERE scope=? AND mechanism=?",
                (metric_scope, row["mechanism"]))]
            row["scored_forecasts"][name] = dict(raw=aux_raw, corrected=aux_raw * math.exp(median(past) if past else 0),
                                                 scope=metric_scope, method="scope_median")
        if "selection" in plan:
            row["guard_predictions"] = {m: metrics[m] for m in guards}
        history = [r for r, in db.execute(
            "SELECT residual FROM observations WHERE scope=? AND mechanism=?", (scope, mechanism))]
        logs = sorted(history)
        shift = median(logs) if logs else 0
        row.update(status="projected", raw=raw, estimate=raw * math.exp(shift),
                   history=len(logs))
        # Empirical envelope of prior comparable observations, not a confidence interval.
        if len(logs) >= 3:
            row.update(low=raw * math.exp(logs[0]), high=raw * math.exp(logs[-1]))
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
    selection = None
    if "selection" in plan:
        if "iteration" not in plan:
            raise ValueError("selection requires a tuning round")
        ranking, selection = select(db, scope, rows, plan, study, direction)
    report = {"ranking": ranking, "study": study, "scope": scope, "conditions": conditions, "metric": metric,
              "candidates": rows, "source": "predict_agent", "predictor": estimates["predictor"],
              "frozen_at": datetime.now(timezone.utc).isoformat(), "inputs": identity,
              "required_metrics": required}
    if "task" in plan or "iteration" in plan:
        if "experience_sources" in plan:
            sources = plan["experience_sources"]
            if not isinstance(sources, list) or not all(isinstance(x, str) for x in sources) or len(set(sources)) != len(sources):
                raise ValueError("experience_sources must contain unique study IDs")
            for source in sources:
                if not db.execute("SELECT 1 FROM tuning_rounds WHERE study=? AND outcome IS NOT NULL", (source,)).fetchone():
                    raise ValueError("unknown or unfinished experience source")
            report["experience_sources"] = sources
        if "transfer_predictions" in plan:
            claims = plan["transfer_predictions"]
            if not isinstance(claims, dict):
                raise ValueError("transfer_predictions must be keyed by source study")
            for source, claim in claims.items():
                if source not in report.get("experience_sources", []):
                    raise ValueError("transfer claim needs a frozen experience source")
                for field in ("rationale", "reversal_condition"):
                    if field in claim and (not isinstance(claim[field], str) or not claim[field].strip()):
                        raise ValueError(f"transfer claim needs nonempty {field}")
                if any(claim[k] not in rows for k in ("better","worse","without_memory")) or claim["better"] == claim["worse"]:
                    raise ValueError("transfer claim requires a distinct pair and counterfactual candidate")
            report["transfer_predictions"] = claims
        if selection:
            report["selection"] = selection
        report.update(select_round(db, study, plan, rows, ranking, scope, selection))
    db.execute("INSERT INTO studies VALUES(?,?,?)", (study, json.dumps(identity, sort_keys=True),
                                                     json.dumps(report)))
    return report


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def predict(db, args):
    plan_bytes = args.plan.read_bytes()
    forecast_bytes = args.forecast.read_bytes()
    plan = json.loads(plan_bytes, object_pairs_hook=unique_keys)
    estimates = json.loads(forecast_bytes, object_pairs_hook=unique_keys)
    joint = args.joint_design
    if (args.tuning_round or joint) and not {"task", "iteration", "versions"} <= plan.keys():
        raise ValueError("tuning rounds require task, iteration and versions in the plan")
    if joint:
        if "designs" not in plan:
            raise ValueError("joint tuning requires candidate designs")
        for key, item in estimates["candidates"].items():
            if not item.get("local_probes") and not item.get("probe_limit"):
                raise ValueError(f"supply local probes or a specific probe_limit for {key}")
    plan_hash = hashlib.sha256(plan_bytes).hexdigest()
    if estimates["plan_sha256"] != plan_hash:
        raise ValueError("agent forecast is for a different frozen plan")
    predictor = estimates["predictor"]
    for field in ("model", "protocol", "session_id"):
        if not isinstance(predictor[field], str) or not predictor[field].strip():
            raise ValueError(f"missing predictor {field}")
    # Calibration follows a model and protocol across sessions, independently of older sources.
    revision = ["predict_agent", predictor["model"], predictor["protocol"]]
    identity = {"revision": revision, "plan": plan_hash,
                "forecast": hashlib.sha256(forecast_bytes).hexdigest()}
    db.execute("BEGIN IMMEDIATE")
    prior = db.execute("SELECT identity,forecast FROM studies WHERE study=?", (args.study,)).fetchone()
    if prior:
        if json.loads(prior[0]) != identity:
            raise ValueError("frozen study differs; use a new version ID")
        return json.loads(prior[1])
    return freeze(db, args.study, plan, estimates, identity, args.forecast.parent)


def dispatch(report):
    """Describe the decision, including stochastic or cost-aware selection."""
    if "benchmark" not in report:
        return None
    policy = report.get("selection", {}).get("settings", {}).get("policy", "median")
    key = report["benchmark"]
    row = report["candidates"][key]
    field = "estimate" if policy == "median" else policy
    return {"candidate": key, "policy": policy, "ranking_input": row[field],
            "input_kind": {"random": "random_key", "thompson": "posterior_draw"}.get(policy, "point_forecast")}


def point_errors(row, metric, primary, measured):
    forecast = row.get("scored_forecasts", {}).get(metric)
    if metric == primary:
        method = "posterior_mean" if "posterior_mean" in row else "scope_median"
        forecast = dict(raw=row["raw"], corrected=row.get("posterior_mean", row["estimate"]), method=method)
    if forecast is None:
        return None
    raw, corrected = forecast["raw"], forecast["corrected"]
    score = dict(raw=raw, corrected=corrected, actual=measured, method=forecast["method"],
                 raw_absolute_error=abs(raw-measured), corrected_absolute_error=abs(corrected-measured),
                 raw_log_error=math.log(raw)-math.log(measured),
                 corrected_log_error=math.log(corrected)-math.log(measured))
    if metric in row.get("ranges", {}):
        low, high = row["ranges"][metric]
        score.update(scenario_range=[low, high], within_scenario_range=low <= measured <= high)
    return score


def observe(db, args):
    db.execute("BEGIN IMMEDIATE")
    item = db.execute("SELECT forecast FROM studies WHERE study=?", (args.study,)).fetchone()
    if not item:
        raise ValueError("no frozen forecast")
    report = json.loads(item[0])
    if report.get("selection", {}).get("settings", {}).get("audit_pool"):
        raise ValueError("held-out audit pools cannot train the selector")
    observed = read(args.benchmark)
    conditions, runs = validate(observed)
    if conditions != report["conditions"] or observed.get("variant") != args.candidate:
        raise ValueError("candidate or benchmark conditions differ from frozen prediction")
    if "benchmark" in report and args.candidate != report["benchmark"]:
        raise ValueError("only the frozen forecast winner receives an end-to-end benchmark")
    row = report["candidates"][args.candidate]
    if row["status"] != "projected":
        raise ValueError("unsupported forecasts cannot calibrate estimates")
    measurements = [positive(run["metrics"][report["metric"]]) for run in runs]
    actual = median(measurements)
    logs = [math.log(value) for value in measurements]
    center = median(logs)
    log_mad = median(abs(value-center) for value in logs)
    sha = digest(args.benchmark)
    prior = db.execute("SELECT evidence FROM observations WHERE study=? AND candidate=?",
                       (args.study, args.candidate)).fetchone()
    if not prior and "iteration" in report and db.execute(
            "SELECT outcome FROM tuning_rounds WHERE study=?", (args.study,)).fetchone()[0]:
        raise ValueError("cannot add observations to a closed round")
    if prior and sha != prior[0]:
        raise ValueError("conflicting feedback for this candidate")
    limits = report.get("selection", {}).get("settings", {}).get("max_measured_latency_ms", {})
    if limits:
        values = {key: median(positive(run["metrics"][key]) for run in runs) for key in limits}
        db.execute("INSERT OR IGNORE INTO measured_limits VALUES(?,?,?)",
                   (args.study,json.dumps(values),all(values[k] <= v for k,v in limits.items())))
    scores = {}
    scopes = {name: fc["scope"] for name, fc in row.get("scored_forecasts", {}).items()}
    scopes[report["metric"]] = report["scope"]
    for metric, scope in scopes.items():
        values = [run["metrics"].get(metric) for run in runs]
        if any(value is None or value <= 0 for value in values):
            if metric in report.get("required_metrics", []):
                raise ValueError(f"missing positive measured value for required metric {metric}")
            continue
        measured = median(values)
        score = point_errors(row, metric, report["metric"], measured)
        scores[metric] = score
        db.execute("INSERT OR IGNORE INTO forecast_scores VALUES(?,?,?,?,?,?,?,?,?)",
                   (args.study, args.candidate, metric, scope, row["mechanism"],
                    score["method"], score["raw"], score["corrected"], measured))
    residual = math.log(actual / row["raw"])
    db.execute("INSERT OR IGNORE INTO observations VALUES(?,?,?,?,?,?)",
               (args.study, args.candidate, report["scope"], row["mechanism"], residual, sha))
    db.execute("INSERT OR IGNORE INTO observation_noise VALUES(?,?,?,?)",
               (args.study, args.candidate, len(logs), log_mad))
    return {"candidate": args.candidate, "raw": row["raw"], "estimate": row["estimate"],
            "actual": actual, "log_residual": residual, "forecast_scores": scores, "dispatch": dispatch(report)}


def finish(db, args):
    """Seal a measured decision or a documented failed validation; replay is idempotent."""
    db.execute("BEGIN IMMEDIATE")
    row = db.execute("""SELECT s.forecast,r.outcome FROM tuning_rounds r
        JOIN studies s USING(study) WHERE r.study=?""", (args.study,)).fetchone()
    if not row:
        raise ValueError("no frozen tuning round")
    report = json.loads(row[0])
    if report.get("selection", {}).get("settings", {}).get("audit_pool"):
        raise ValueError("use audit-pool for a held-out study")
    winner = report["benchmark"]
    if args.candidate != winner:
        raise ValueError("decision must refer to the selected candidate")
    evidence = digest(args.evidence)
    measured = db.execute("SELECT evidence FROM observations WHERE study=? AND candidate=?",
                          (args.study, winner)).fetchone()
    if not measured and args.verdict != "validation_failed":
        raise ValueError("record the comparable end-to-end observation first")
    if args.verdict == "accepted" and report.get("selection", {}).get("settings", {}).get("max_measured_latency_ms"):
        if db.execute("SELECT passed FROM measured_limits WHERE study=?", (args.study,)).fetchone() != (1,):
            raise ValueError("candidate failed frozen measured latency limits")
    outcome = {"candidate": winner, "verdict": args.verdict, "evidence_sha256": evidence,
               "benchmark_sha256": measured[0] if measured else None, "carry": report["carry"]}
    detail = getattr(args, "experience", None)
    if "selection" in report and not detail:
        raise ValueError("supply structured --experience for a policy round")
    if detail:
        exp = read(detail)
        reasons = {"accepted": {"improvement"}, "rejected": {"no_gain", "slo_violation", "quality_failure"},
                   "validation_failed": {"deployment_failure", "quality_failure", "measurement_failure"}}
        if exp["reason"] not in reasons[args.verdict] or not isinstance(exp["baseline"], str) or not exp["baseline"].strip():
            raise ValueError("experience requires a baseline ID and a reason consistent with the verdict")
        sources = exp.get("used_studies", [])
        if not isinstance(sources, list) or not all(isinstance(x, str) for x in sources):
            raise ValueError("used_studies must contain study IDs")
        if sorted(sources) != sorted(report.get("experience_sources", [])):
            raise ValueError("experience sources must match the pre-decision plan")
        outcome["experience"] = {"baseline": exp["baseline"], "reason": exp["reason"],
                                 "used_studies": sources}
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
    result = {"concordance_method": "scope_median", "dispatch": dispatch(report),
              "observed_candidates": len(measured), "all_candidates": len(report["candidates"]),
            "comparable_pairs": resolved, "concordant_pairs": concordant, "best_observed": best,
            "best_observed_shortlisted": any(report["candidates"][k]["shortlist"] for k in best)
            if best else None}
    if "iteration" in report:
        outcome = db.execute("SELECT outcome FROM tuning_rounds WHERE study=?", (args.study,)).fetchone()[0]
        result.update(benchmark=report["benchmark"], carry=report["carry"],
                      outcome=json.loads(outcome) if outcome else None)
    return result


def scorecard(db, args):
    """Summarize paired errors for this study's model and hardware across recorded observations."""
    item = db.execute("SELECT forecast FROM studies WHERE study=?", (args.study,)).fetchone()
    if not item:
        raise ValueError("no frozen forecast")
    report = json.loads(item[0])
    hardware, _, _, study_conditions, _, study_revision = json.loads(report["scope"])
    model = report["conditions"]["model"]
    groups = {}
    for scope, metric, method, raw, corrected, actual in db.execute(
            "SELECT scope,metric,method,raw,corrected,actual FROM forecast_scores ORDER BY study,candidate,metric"):
        card, _, _, conditions, _, revision = json.loads(scope)
        if metric == "objective_index" and conditions.get("objective_definition") != study_conditions.get("objective_definition"):
            continue
        if card == hardware and conditions["model"] == model and revision == study_revision:
            groups.setdefault((metric, method), []).append((raw, corrected, actual))
    metrics = []
    for (metric, method), pairs in sorted(groups.items()):
        summary = {"metric": metric, "method": method, "count": len(pairs)}
        for idx, name in enumerate(("raw", "corrected")):
            errors = [row[idx] - row[2] for row in pairs]
            logs = [math.log(row[idx]) - math.log(row[2]) for row in pairs]
            summary[f"{name}_mae"] = sum(map(abs, errors)) / len(pairs)
            summary[f"{name}_mean_abs_log_error"] = sum(map(abs, logs)) / len(pairs)
            summary[f"{name}_median_log_bias"] = median(logs)
        abs_errors = [(abs(raw-actual), abs(corrected-actual)) for raw, corrected, actual in pairs]
        summary["improved"] = sum(b < a for a, b in abs_errors)
        summary["tied"] = sum(a == b for a, b in abs_errors)
        metrics.append(summary)
    return {"hardware": hardware, "model": model, "metrics": metrics}


def audit_pool(db, args):
    """Score frozen policies against separately collected results, without updating history."""
    item = db.execute("SELECT forecast FROM studies WHERE study=?", (args.study,)).fetchone()
    if not item:
        raise ValueError("no frozen forecast")
    report = json.loads(item[0])
    selection = report.get("selection", {})
    if not selection.get("settings", {}).get("audit_pool"):
        raise ValueError("declare an audit pool before collecting measurements")
    bundle = read(args.results)
    if bundle["study"] != args.study or set(bundle["candidates"]) != set(report["versions"]):
        raise ValueError("audit requires all six frozen candidates for this study")
    feasible = {}
    measurements = {}
    limits = dict(selection["settings"].get("max_mean_latency_ms", {}))
    for key, value in selection["settings"].get("max_measured_latency_ms", {}).items():
        limits[key] = min(limits.get(key, value), value)
    for key, entry in bundle["candidates"].items():
        manifest = args.results.parent / entry["manifest"]
        if digest(manifest) != report["versions"][key]:
            raise ValueError(f"deployed audit version differs for {key}")
        hours = positive(entry["card_hours"])
        evidence = args.results.parent / entry["evidence"]
        status = entry["status"]
        measurements[key] = {"status": status, "card_hours": hours, "evidence_sha256": digest(evidence)}
        if status in ("deployment_failure", "quality_failure", "measurement_failure"):
            continue
        if status != "measured":
            raise ValueError(f"unknown audit status for {key}")
        bench = read(evidence)
        conditions, runs = validate(bench)
        if conditions != report["conditions"] or bench.get("variant") != key:
            raise ValueError(f"audit benchmark differs from frozen conditions or candidate for {key}")
        values = {m: median(positive(run["metrics"][m]) for run in runs)
                  for m in {report["metric"], *report.get("required_metrics", []), *limits}}
        measurements[key]["metrics"] = values
        row = report["candidates"][key]
        measurements[key]["forecast_scores"] = {
            metric: score for metric, actual in values.items()
            if (score := point_errors(row, metric, report["metric"], actual)) is not None}
        if all(values[m] <= v for m, v in limits.items()):
            feasible[key] = values[report["metric"]]
    best = None
    if feasible:
        choose = max if METRICS[report["metric"]] == "higher" else min
        best = choose(feasible.values())
    policies = {}
    for policy, ranking in selection["rankings"].items():
        winner = ranking[0]
        value = feasible.get(winner)
        pairs = [(feasible[a], feasible[b]) for a, b in combinations(ranking, 2)
                 if a in feasible and b in feasible and feasible[a] != feasible[b]]
        higher = METRICS[report["metric"]] == "higher"
        policies[policy] = {"candidate": winner, "feasible": value is not None,
                            "feasible_order_pairs": len(pairs),
                            "concordant_order_pairs": sum((a > b) == higher for a, b in pairs),
                            "card_hours": measurements[winner]["card_hours"],
                            "absolute_gap_to_best_feasible": abs(best-value) if value is not None else None}
    return {"study": args.study, "dispatch": dispatch(report), "missing_performance": [k for k, m in measurements.items()
                                                      if m["status"] == "measurement_failure"],
            "audit_card_hours": sum(m["card_hours"] for m in measurements.values()),
            "best_feasible": best, "measurements": measurements, "policies": policies}


def transfer_trust(db, args):
    from collections import defaultdict
    labels = defaultdict(list)
    evidence_by_study = {}
    reports = []
    for study, blob, outcome in db.execute("""SELECT study,forecast,outcome FROM tuning_rounds
            JOIN studies USING(study) WHERE outcome IS NOT NULL ORDER BY study"""):
        report = json.loads(blob)
        reports.append((study, report))
        decision = json.loads(outcome)
        evidence_by_study[study] = decision.get("evidence_sha256")
        if decision["verdict"] == "validation_failed" or decision.get("experience", {}).get("reason") in ("quality_failure","slo_violation"):
            continue
        winner = report["benchmark"]
        evidence = db.execute("SELECT residual FROM observations WHERE study=? AND candidate=?", (study,winner)).fetchone()
        if evidence:
            labels[report["scope"],report["versions"][winner]].append(report["candidates"][winner]["raw"]*math.exp(evidence[0]))
    groups = defaultdict(dict)
    decisions = defaultdict(list)
    for study, report in reports:
        scope = report["scope"]
        hardware, backend = json.loads(scope)[:2]
        for source, claim in report.get("transfer_predictions", {}).items():
            a,b = (report["versions"][claim[k]] for k in ("better","worse"))
            left,right = labels[scope,a],labels[scope,b]
            mechanism = report["candidates"][claim["better"]]["mechanism"]
            group = source, hardware, backend, mechanism
            votes = groups[group]
            # Replays of the same evidence pair contribute only once.
            key = (scope,a,b)
            votes[key] = None
            if left and right and not math.isclose(median(left),median(right)):
                votes[key] = (median(left)>median(right)) == (METRICS[report["metric"]] == "higher")
            decisions[group].append({
                "source_evidence_sha256": evidence_by_study.get(source),
                "better_version": a, "worse_version": b,
                "better_measured_median": median(left) if left else None,
                "worse_measured_median": median(right) if right else None,
                "study": study, "better": claim["better"], "worse": claim["worse"],
                "without_memory": claim["without_memory"], "dispatched": report["benchmark"],
                "differs_from_counterfactual": report["benchmark"] != claim["without_memory"],
                "preferred_was_dispatched": report["benchmark"] == claim["better"],
                "pair_correct": votes[key], "rationale": claim.get("rationale"),
                "reversal_condition": claim.get("reversal_condition")})
    result = []
    for (source,hardware,backend,mechanism), votes in groups.items():
        wins = sum(v is True for v in votes.values())
        count = sum(v is not None for v in votes.values())
        result.append(dict(source=source,hardware=hardware,backend=backend,mechanism=mechanism,
                           correct=wins,resolved=count,unresolved=len(votes)-count,weight=(1+wins)/(2+count),
                           decisions=decisions[source,hardware,backend,mechanism]))
    return result


def experiences(db, args):
    result = []
    for study, frozen, outcome in db.execute("""SELECT study,forecast,outcome FROM tuning_rounds
            JOIN studies USING(study) WHERE outcome IS NOT NULL ORDER BY study"""):
        report, decision = json.loads(frozen), json.loads(outcome)
        key = decision["candidate"]
        row = report["candidates"][key]
        if args.mechanism and row["mechanism"] != args.mechanism:
            continue
        obs = db.execute("SELECT residual FROM observations WHERE study=? AND candidate=?",
                         (study, key)).fetchone()
        result.append({"study": study, "task": report["task"], "iteration": report["iteration"],
                       "scope": json.loads(report["scope"]), "mechanism": row["mechanism"],
                       "version": report["versions"][key], "raw": row["raw"],
                       "actual": row["raw"] * math.exp(obs[0]) if obs else None, **decision})
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--study", required=True)
    subs = parser.add_subparsers(dest="command", required=True)
    p = subs.add_parser("predict")
    for flag in ("plan", "forecast"):
        p.add_argument("--" + flag, type=Path, required=True)
    p.add_argument("--tuning-round", action="store_true", help="require a six-candidate tuning plan")
    p.add_argument("--joint-design", action="store_true",
                   help="require six joint designs with local evidence or a stated measurement limit")
    o = subs.add_parser("observe")
    o.add_argument("--candidate", required=True)
    o.add_argument("--benchmark", type=Path, required=True)
    f = subs.add_parser("finish")
    f.add_argument("--candidate", required=True)
    f.add_argument("--verdict", choices=("accepted", "rejected", "validation_failed"), required=True)
    f.add_argument("--evidence", type=Path, required=True)
    f.add_argument("--experience", type=Path, help="structured baseline, reason and prior studies")
    subs.add_parser("scorecard")
    subs.add_parser("audit")
    subs.add_parser("transfer-trust")
    pool = subs.add_parser("audit-pool")
    pool.add_argument("results", type=Path)
    experience = subs.add_parser("experience")
    experience.add_argument("--mechanism")
    args = parser.parse_args()
    try:
        with connect(args.db) as db:
            result = {"predict": predict, "observe": observe, "finish": finish, "audit": audit,
                      "scorecard": scorecard, "transfer-trust": transfer_trust, "audit-pool": audit_pool, "experience": experiences}[args.command](db, args)
        print(json.dumps(result, indent=2, ensure_ascii=False))
    except (ValueError, KeyError, TypeError, OverflowError, OSError, sqlite3.Error) as exc:
        parser.exit(1, f"prediction: {exc}\n")


if __name__ == "__main__":
    main()
