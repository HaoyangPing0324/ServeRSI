"""Single-host durable claims for the shared analyze role; no queue or polling."""
import argparse
import json
import sqlite3


def record(db, hypothesis, conditions, owner, verdict=None, evidence=None):
    key = json.dumps([hypothesis, conditions], ensure_ascii=False)
    db.execute("""CREATE TABLE IF NOT EXISTS claims (
        key TEXT PRIMARY KEY, owner TEXT NOT NULL, verdict TEXT, evidence TEXT)""")
    with db:
        db.execute("BEGIN IMMEDIATE")
        if verdict is None:
            db.execute("INSERT OR IGNORE INTO claims(key,owner) VALUES(?,?)", (key, owner))
        row = db.execute("SELECT owner,verdict,evidence FROM claims WHERE key=?", (key,)).fetchone()
        if row is None:
            raise ValueError("claim before recording a result")
        assigned, old_verdict, old_evidence = row
        if verdict is not None:
            if not evidence or owner != assigned or (old_verdict and (verdict,evidence) != (old_verdict,old_evidence)):
                raise ValueError("owner, result or evidence conflicts with claim")
            db.execute("UPDATE claims SET verdict=?,evidence=? WHERE key=?", (verdict,evidence,key))
            old_verdict, old_evidence = verdict, evidence
        return {"owner": assigned, "verdict": old_verdict or "in_progress", "evidence": old_evidence,
                "may_start": assigned == owner and old_verdict is None}


def assign_direction(db, direction, owner, release=False):
    """Reserve one project-wide exploration direction for one active task attempt."""
    if not direction.strip() or not owner.strip():
        raise ValueError("direction and owner must be nonempty")
    db.execute("""CREATE TABLE IF NOT EXISTS directions (
        direction TEXT PRIMARY KEY, owner TEXT NOT NULL UNIQUE)""")
    with db:
        db.execute("BEGIN IMMEDIATE")
        if release:
            db.execute("DELETE FROM directions WHERE direction=? AND owner=?", (direction, owner))
        else:
            db.execute("INSERT OR IGNORE INTO directions VALUES(?,?)", (direction, owner))
        row = db.execute("SELECT owner FROM directions WHERE direction=?", (direction,)).fetchone()
        assigned = row[0] if row else None
        if not release and assigned != owner:
            raise ValueError("direction or task already assigned; choose a different direction or release the task")
        return {"direction": direction, "owner": assigned, "active": assigned is not None}


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--direction", help="reserve a project-wide canonical direction for this task attempt")
    p.add_argument("--release", action="store_true")
    p.add_argument("--hypothesis")
    p.add_argument("--conditions")
    for name in ("db","owner"):
        p.add_argument("--"+name, required=True)
    p.add_argument("--verdict", choices=("effective","failed","inconclusive"))
    p.add_argument("--evidence")
    args = p.parse_args()
    try:
        with sqlite3.connect(args.db, timeout=30) as conn:
            if args.direction:
                if any((args.hypothesis, args.conditions, args.verdict, args.evidence)):
                    p.error("direction reservations and hypothesis records are separate operations")
                result = assign_direction(conn, args.direction, args.owner, args.release)
            else:
                if not args.hypothesis or not args.conditions or args.release:
                    p.error("supply --direction or both --hypothesis and --conditions")
                result = record(conn, args.hypothesis, args.conditions, args.owner, args.verdict, args.evidence)
            print(json.dumps(result, ensure_ascii=False))
    except (ValueError, sqlite3.Error) as exc:
        p.exit(1, f"{exc}\n")
