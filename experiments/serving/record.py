import json
import os

os.environ["LLM_PROVIDERS"] = "gpu"

import uuid

from assistant import agent
from assistant.config import BASE_DIR
from assistant.gateway import Gateway
from eval.eval_tasks import cases, held_out

WORKLOAD = BASE_DIR / "data" / "workload.jsonl"

if __name__ == "__main__":
    asked, open_call = [], Gateway._options

    def noted(self, provider, options, thinking):
        final = open_call(self, provider, options, thinking)
        asked.append(final)
        return final

    chat, stream = Gateway.chat, Gateway.stream

    def watched(call, streams):
        def run(self, messages, **options):
            before = len(asked)
            result = call(self, messages, **options)
            if streams:
                result = iter(list(result))
            if len(asked) > before:
                rows.append({"messages": messages, "streams": streams, "options": asked[before]})
            return result
        return run

    rows = []
    Gateway._options, Gateway.chat, Gateway.stream = noted, watched(chat, False), watched(stream, True)
    for _, _, turns, _ in [*cases(), *held_out()]:
        session = uuid.uuid4().hex
        for message in turns:
            agent.handle_chat(session, session, message)
    WORKLOAD.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows))
    print(len(rows), "requests in", WORKLOAD)
