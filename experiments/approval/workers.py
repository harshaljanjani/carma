import os
import sys
import time

import psycopg

from assistant import db

URL = os.environ["CARMA_TEST_DB"]
db.DATABASE_URL = URL

from assistant import memory


def note(text):
    with psycopg.connect(URL, autocommit=True) as conn:
        conn.execute("INSERT INTO told (viewing, text) VALUES (%s, %s)", (int(sys.argv[3]), text))


def table(action, viewing):
    if action == "decide":
        memory.decide(viewing, "confirmed")
    else:
        news = memory.decisions_to_tell(f"customer-{viewing}")
        for decision in news:
            note(decision["decision"])
        memory.mark_told([decision["id"] for decision in news])


def graph(action, viewing):
    from typing import TypedDict

    from langgraph.checkpoint.postgres import PostgresSaver
    from langgraph.graph import END, START, StateGraph
    from langgraph.types import Command, interrupt

    class State(TypedDict, total=False):
        viewing: int
        decision: str

    def wait(state):
        return {"decision": interrupt({"viewing": state["viewing"]})}

    def record(state):
        with psycopg.connect(URL, autocommit=True) as conn:
            conn.execute("UPDATE bookings SET decision = %s WHERE id = %s", (state["decision"], state["viewing"]))

    def tell(state):
        note(state["decision"])

    steps = StateGraph(State)
    for step in (wait, record, tell):
        steps.add_node(step.__name__, step)
    steps.add_edge(START, "wait")
    steps.add_edge("wait", "record")
    steps.add_edge("record", "tell")
    steps.add_edge("tell", END)
    with PostgresSaver.from_conn_string(URL) as saver:
        saver.setup()
        flow = steps.compile(checkpointer=saver)
        config = {"configurable": {"thread_id": str(viewing)}}
        print("ready", flush=True)
        if action == "start":
            flow.invoke({"viewing": viewing}, config)
        else:
            waiting = flow.get_state(config).next == ("wait",)
            flow.invoke(Command(resume="confirmed") if waiting else None, config)


if __name__ == "__main__":
    design, action = sys.argv[1], sys.argv[2]
    started = time.perf_counter()
    if design == "table":
        memory.list_bookings("warm-up")
        print("ready", flush=True)
        table(action, int(sys.argv[3]))
    else:
        graph(action, int(sys.argv[3]))
    print(f"done {time.perf_counter() - started:.3f}", flush=True)
