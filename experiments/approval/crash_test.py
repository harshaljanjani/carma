import datetime as dt
import os
import random
import subprocess
import sys
import time

import psycopg

from assistant import db, memory
from assistant.slots import ZONE
from eval.sandbox import use_throwaway_database
from experiments.manifest import save

TRIALS = 60
LONGEST_LIFE_S = 0.03


def run(design, action, viewing, kill_after=None):
    worker = subprocess.Popen(
        [sys.executable, "-m", "experiments.approval.workers", design, action, str(viewing)],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, env=os.environ | {"CARMA_TEST_DB": db.DATABASE_URL},
    )
    worker.stdout.readline()
    if kill_after is not None:
        time.sleep(kill_after)
        worker.kill()
    worker.wait()
    return worker.returncode == 0


def trial(design, number, rng):
    start = dt.datetime.now(ZONE).replace(hour=9, minute=0, second=0, microsecond=0) + dt.timedelta(days=number + 2)
    viewing = memory.create_booking("customer", 1, start)
    with db.connect() as conn:
        conn.execute("INSERT INTO users (user_id) VALUES (%s) ON CONFLICT DO NOTHING", (f"customer-{viewing}",))
        conn.execute("UPDATE bookings SET user_id = %s WHERE id = %s", (f"customer-{viewing}", viewing))
    actions = ["decide", "tell"] if design == "table" else ["start", "resume"]
    killed = 0
    for action in actions:
        killed += not run(design, action, viewing, rng.uniform(0, LONGEST_LIFE_S))
        run(design, action, viewing)
    with db.connect() as conn:
        decision = conn.execute("SELECT decision FROM bookings WHERE id = %s", (viewing,)).fetchone()["decision"]
        told = conn.execute("SELECT count(*) AS n FROM told WHERE viewing = %s", (viewing,)).fetchone()["n"]
        conn.execute("DELETE FROM bookings WHERE id = %s", (viewing,))
    return {"killed": killed, "decision_kept": decision == "confirmed", "times_told": told}


if __name__ == "__main__":
    use_throwaway_database()
    memory.list_bookings("warm-up")
    with psycopg.connect(db.DATABASE_URL, autocommit=True) as conn:
        conn.execute("CREATE TABLE told (viewing BIGINT, text TEXT)")
    results = {}
    for design in ("table", "graph"):
        rng = random.Random(7)
        rows = [trial(design, number, rng) for number in range(TRIALS)]
        results[design] = {
            "trials": TRIALS, "processes_killed": sum(r["killed"] for r in rows),
            "decisions_lost": sum(not r["decision_kept"] for r in rows),
            "never_told": sum(r["times_told"] == 0 for r in rows), "told_twice": sum(r["times_told"] > 1 for r in rows),
        }
        print(design, results[design], flush=True)
    print(save("approval-crashes", {"longest_life_s": LONGEST_LIFE_S}, results, ["langgraph", "langgraph-checkpoint-postgres"]))
