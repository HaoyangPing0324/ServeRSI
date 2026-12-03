"""Plan shared hardware measurements using discrete value of sample information."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import sqlite3
import subprocess
import time


def number(x, *, positive=False):
    if type(x) not in (int, float) or not math.isfinite(x) or x < 0 or (positive and x == 0):
        raise ValueError("invalid cost, probability or normalized utility")
    return x


def canonical(x):
    return json.dumps(x, sort_keys=True, allow_nan=False)


def fingerprint(x):
    return hashlib.sha256(canonical(x).encode()).hexdigest()


def profile(db, spec, collect):
    identity = spec["identity"]
    if not all(isinstance(identity.get(k), str) and identity[k].strip()
               for k in ("hardware", "runtime", "topology", "revision")):
        raise ValueError("profile needs exact hardware/runtime/topology/simulator revision")
    db.execute("CREATE TABLE IF NOT EXISTS profile_data (key TEXT PRIMARY KEY, data TEXT NOT NULL)")
    fields = {}
    for name, recipe in spec["fields"].items():
        key = fingerprint([identity, name, recipe])
        cached = db.execute("SELECT data FROM profile_data WHERE key=?", (key,)).fetchone()
        if cached:
            fields[name] = json.loads(cached[0])
            continue
        if not recipe.get("consumer"):
            fields[name] = {"status": "missing_model_path"}
            continue
        if not collect or collect != name:
            fields[name] = {"status": "missing_measurement", "consumer": recipe["consumer"]}
            continue
        argv = recipe["argv"]
        if not isinstance(argv, list) or not argv or not all(isinstance(a, str) for a in argv):
            raise ValueError("probe argv must be a list of strings")
        # Serialize rare first-time probes, including simultaneous role creation.
        db.execute("BEGIN IMMEDIATE")
        cached = db.execute("SELECT data FROM profile_data WHERE key=?", (key,)).fetchone()
        if cached:
            fields[name] = json.loads(cached[0])
            db.commit()
            continue
        start = time.monotonic()
        output = subprocess.check_output(argv, timeout=number(recipe["timeout_s"], positive=True))
        value = json.loads(output)
        if value["unit"] != recipe["unit"] or value["hardware"] != identity["hardware"]:
            raise ValueError("probe unit or hardware differs")
        number(value["value"])
        entry = {"status": "measured", "output": value, "seconds": time.monotonic()-start,
                 "consumer": recipe["consumer"], "stdout_sha256": hashlib.sha256(output).hexdigest()}
        db.execute("INSERT INTO profile_data VALUES(?,?)", (key, canonical(entry)))
        db.commit()
        fields[name] = entry
    if collect and collect not in fields:
        raise ValueError("unknown probe field")
    return {"identity": identity, "fields": fields}


def information(tasks):
    """For each task compare best current utility to best utility after seeing a signal."""
    total = 0.0
    for task in tasks.values():
        scenarios = task["scenarios"]
        prior = {}
        conditional = {}
        mass = 0.0
        for state in scenarios:
            prob = number(state["p"], positive=True)
            mass += prob
            utilities = state["utility"]
            if not utilities or (prior and prior.keys() != utilities.keys()):
                raise ValueError("all scenarios require the same candidates")
            group = conditional.setdefault(state["signal"], {})
            for key, utility in utilities.items():
                weighted = prob * number(utility)
                prior[key] = prior.get(key, 0) + weighted
                group[key] = group.get(key, 0) + weighted
        if not math.isclose(mass, 1):
            raise ValueError("scenario probabilities must sum to one")
        weight = number(task.get("weight", 1))
        after = math.fsum(max(group.values()) for group in conditional.values())
        before = max(prior.values())
        if not math.isclose(after, before, rel_tol=1e-13):
            total += weight * max(0.0, after - before)
    return max(0.0, total)


def plan(db, bundle):
    project, epoch = bundle["project"], bundle["epoch"]
    budget = number(bundle["budget_card_hours"], positive=True)
    db.execute("CREATE TABLE IF NOT EXISTS measurement_budgets (project TEXT PRIMARY KEY, cap REAL)")
    db.execute("""CREATE TABLE IF NOT EXISTS measurements (project TEXT, epoch TEXT, input TEXT,
        decision TEXT, actual REAL, evidence TEXT, PRIMARY KEY(project,epoch))""")
    db.execute("BEGIN IMMEDIATE")
    old = db.execute("SELECT input,decision FROM measurements WHERE project=? AND epoch=?", (project, epoch)).fetchone()
    if old:
        if old[0] != fingerprint(bundle):
            raise ValueError("conflicting replay of frozen decision")
        return json.loads(old[1])
    db.execute("INSERT OR IGNORE INTO measurement_budgets VALUES(?,?)", (project,budget))
    if db.execute("SELECT cap FROM measurement_budgets WHERE project=?", (project,)).fetchone()[0] != budget:
        raise ValueError("project budget differs")
    used = 0
    occupied = set()
    completed = set()
    active_directions = []
    for decision, actual in db.execute("SELECT decision,actual FROM measurements WHERE project=?", (project,)):
        job = json.loads(decision)
        if actual is None:
            used += job["card_hours"]
            occupied.update(job["resources"])
            if job.get("direction"):
                active_directions.append((job["direction"],job.get("conditions")))
            occupied.add(("action",job["id"]))
        else:
            used += actual
            completed.add(job["id"])
    choices = []
    for key, action in bundle["actions"].items():
        resources = action["resources"]
        if not isinstance(resources,list) or not resources or not all(isinstance(r,str) and r for r in resources):
            raise ValueError("supply exact resource identities")
        if type(action["cards"]) is not int or action["cards"] < 1:
            raise ValueError("cards must be a positive integer")
        hours = number(action["seconds"], positive=True) * number(action["cards"], positive=True) / 3600
        gain = information(action["tasks"])
        if action["kind"] not in ("probe","replicate","benchmark"):
            raise ValueError("unknown action kind")
        if action["kind"] == "replicate" and not all(action.get(k) for k in ("direction","contrast","conditions")):
            raise ValueError("replication needs a direction, conditions and distinguishing observation")
        direction = action.get("direction")
        if any(direction == d and (action["kind"] != "replicate" or action["conditions"] == c)
               for d,c in active_directions):
            continue
        if gain > 0 and hours <= budget-used+1e-12 and not occupied.intersection(resources) and ("action",key) not in occupied and key not in completed:
            choices.append(dict(id=key, kind=action["kind"], resources=resources, gain=gain,
                                score=gain/hours, card_hours=hours, tasks=sorted(action["tasks"]),
                                direction=action.get("direction"), conditions=action.get("conditions"),
                                contrast=action.get("contrast")))
    if not choices:
        return {"id": None, "remaining_card_hours": budget-used}
    winner = min(choices, key=lambda j: (-j["score"],j["id"]))
    db.execute("INSERT INTO measurements VALUES(?,?,?,?,NULL,NULL)", (project,epoch,fingerprint(bundle),canonical(winner)))
    return winner


def settle(db, bundle):
    actual = number(bundle["actual_card_hours"])
    evidence = hashlib.sha256(Path(bundle["evidence"]).read_bytes()).hexdigest()
    db.execute("BEGIN IMMEDIATE")
    where = (bundle["project"], bundle["epoch"])
    row = db.execute("SELECT actual,evidence FROM measurements WHERE project=? AND epoch=?", where).fetchone()
    if not row or (row[0] is not None and row != (actual,evidence)):
        raise ValueError("unknown decision or conflicting settlement")
    db.execute("UPDATE measurements SET actual=?,evidence=? WHERE project=? AND epoch=?", (actual,evidence,*where))
    return {"actual_card_hours": actual, "evidence_sha256": evidence}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True)
    parser.add_argument("command", choices=("profile","reserve","settle","sensitivity","prepare-sensitivity"))
    parser.add_argument("input", type=Path)
    parser.add_argument("--collect", metavar="FIELD", help="execute one configured probe")
    args = parser.parse_args()
    try:
        bundle = json.loads(args.input.read_text())
        with sqlite3.connect(args.db, timeout=60) as db:
            if args.command == "prepare-sensitivity":
                from hardware_sensitivity import prepare
                result = prepare(bundle, args.input.resolve().parent)
            elif args.command == "sensitivity":
                from hardware_sensitivity import sensitivity
                result = sensitivity(bundle, args.input.resolve().parent)
                result["expected_gain"] = information(result["tasks"])
            elif args.command == "profile":
                result = profile(db, bundle, args.collect)
            elif args.command == "reserve":
                result = plan(db, bundle)
            else:
                result = settle(db, bundle)
        print(json.dumps(result, indent=2, ensure_ascii=False))
    except (ValueError, TypeError, KeyError, ImportError, OSError, sqlite3.Error, subprocess.SubprocessError) as exc:
        parser.exit(1, f"measurement planner: {exc}\n")
