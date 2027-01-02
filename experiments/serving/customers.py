import argparse
import json
import random
import statistics
import threading
import time
import uuid

import httpx

QUESTIONS = [
    "show me a toyota", "any suv under 60000 km?", "show me the jeep wrangler", "does it have any recalls?",
    "hello, what can you do?", "show me white cars", "tell me about the volvo", "what's the mileage on the first one?",
    "got anything german?", "show my bookings", "thanks a lot",
]


def customer(url, number, end, pause, rows):
    rng = random.Random(number)
    while time.time() < end:
        with httpx.Client(base_url=url, timeout=180) as http:
            try:
                token = http.post("/auth/guest").raise_for_status().json()["token"]
            except httpx.HTTPError as error:
                rows.append({"at": time.time(), "problem": type(error).__name__})
                time.sleep(1)
                continue
            session, headers = uuid.uuid4().hex, {"Authorization": f"Bearer {token}"}
            for message in rng.sample(QUESTIONS, 5):
                if time.time() < end:
                    rows.append(ask(http, headers, session, message))
                    time.sleep(rng.uniform(0, 2 * pause))


def ask(http, headers, session, message):
    row = {"at": time.time(), "message": message}
    body, began = {"session_id": session, "message": message}, time.perf_counter()
    try:
        with http.stream("POST", "/chat/stream", json=body, headers=headers) as reply:
            reply.raise_for_status()
            for line in reply.iter_lines():
                event = json.loads(line)
                name = {"listings": "cards_s", "token": "first_text_s"}.get(event["type"])
                if name:
                    row.setdefault(name, round(time.perf_counter() - began, 3))
        row |= {"turn_s": round(time.perf_counter() - began, 3), "degraded": event["degraded"]}
    except (httpx.HTTPError, ValueError, KeyError) as error:
        row["problem"] = type(error).__name__
    return row


def summary(rows):
    answered = [row for row in rows if "problem" not in row]
    starts = sorted(row["first_text_s"] for row in answered)
    return {
        "turns": len(rows), "failed": len(rows) - len(answered), "from_rules": sum(row["degraded"] for row in answered),
        "median_start_s": statistics.median(starts) if starts else None,
        "p95_start_s": starts[int(0.95 * (len(starts) - 1))] if starts else None,
    }


def visit(url, customers, seconds, pause):
    rows, end = [], time.time() + seconds
    threads = [threading.Thread(target=customer, args=(url, n, end, pause, rows)) for n in range(customers)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://localhost:8000")
    parser.add_argument("--customers", type=int, default=4)
    parser.add_argument("--seconds", type=int, default=60)
    parser.add_argument("--pause", type=float, default=2, help="average seconds between messages")
    parser.add_argument("--save")
    args = parser.parse_args()
    rows = visit(args.url, args.customers, args.seconds, args.pause)
    if args.save:
        with open(args.save, "w") as out:
            json.dump(rows, out)
    print(json.dumps(summary(rows)))
