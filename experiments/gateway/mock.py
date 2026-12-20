import json

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse

app = FastAPI()
TEXT = "The 2018 Toyota Camry has 60,000 km and is white."
USAGE = {"prompt_tokens": 400, "completion_tokens": 14, "total_tokens": 414}


def chunk(delta, finish=None):
    choice = {"index": 0, "delta": delta, "finish_reason": finish}
    return f"data: {json.dumps({'id': 'x', 'object': 'chat.completion.chunk', 'created': 0, 'model': 'mock', 'choices': [choice]})}\n\n"


@app.post("/v1/chat/completions")
async def completions(request: Request):
    body = await request.json()
    if body.get("stream"):
        parts = [chunk({"role": "assistant", "content": word + " "}) for word in TEXT.split()]
        return StreamingResponse(iter([*parts, chunk({}, "stop"), "data: [DONE]\n\n"]), media_type="text/event-stream")
    message = {"role": "assistant", "content": TEXT}
    choice = {"index": 0, "message": message, "finish_reason": "stop"}
    return JSONResponse(
        {"id": "x", "object": "chat.completion", "created": 0, "model": "mock", "choices": [choice], "usage": USAGE}
    )
