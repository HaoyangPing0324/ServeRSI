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


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("db","hypothesis","conditions","owner"):
        p.add_argument("--"+name, required=True)
    p.add_argument("--verdict", choices=("effective","failed","inconclusive"))
    p.add_argument("--evidence")
    args = p.parse_args()
    try:
        with sqlite3.connect(args.db, timeout=30) as conn:
            print(json.dumps(record(conn,args.hypothesis,args.conditions,args.owner,
                                    args.verdict,args.evidence),ensure_ascii=False))
    except (ValueError, sqlite3.Error) as exc:
        p.exit(1, f"{exc}\n")
