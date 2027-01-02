import os

os.environ.setdefault("LLM_PROVIDERS", "gpu")

import base64
import json
from concurrent.futures import ThreadPoolExecutor
from typing import Literal, Optional

import httpx
from pydantic import BaseModel

from assistant.config import BASE_DIR, PHOTOS_JSON
from assistant.data import all_listings
from assistant.llm import LLMError, gateway, parse, schema_format

PHOTOS = BASE_DIR / "data" / "photos"
ASK = (
    "Look at this photo from a used-car listing. Give the car's main body colour as a buyer would name it, its body type, "
    "and whether the photo makes each one clear. Use null for anything the photo does not show, such as when only the "
    "interior is visible."
)


class Seen(BaseModel):
    view: Literal["outside", "inside", "part of a car", "no car"]
    color: Optional[Literal[
        "black", "white", "silver", "gray", "red", "blue", "green", "gold", "orange", "brown", "beige", "yellow", "purple"
    ]] = None
    color_is_clear: bool
    body_type: Optional[Literal["suv", "sedan", "coupe", "hatchback", "convertible", "pickup", "van", "wagon"]] = None
    body_is_clear: bool


def photo(listing):
    path = PHOTOS / str(listing.listing_id)
    if not path.exists():
        PHOTOS.mkdir(parents=True, exist_ok=True)
        path.write_bytes(httpx.get(listing.photo_url, timeout=30, follow_redirects=True).raise_for_status().content)
    return base64.b64encode(path.read_bytes()).decode()


def look(listing):
    content = [
        {"type": "image_url", "image_url": {"url": f"data:image/webp;base64,{photo(listing)}"}}, {"type": "text", "text": ASK}
    ]
    for temperature in (0, 0.3, 0.6):
        reply = gateway().chat([{"role": "user", "content": content}], step="photo", temperature=temperature, max_tokens=120,
                               response_format=schema_format(Seen))
        try:
            return parse(Seen, reply.content)
        except LLMError:
            continue
    return Seen(view="no car", color_is_clear=False, body_is_clear=False)


def shown(seen):
    if seen.view != "outside":
        return {}
    facts = {"color": seen.color if seen.color_is_clear else None, "body_type": seen.body_type if seen.body_is_clear else None}
    return {name: value for name, value in facts.items() if value}


if __name__ == "__main__":
    cars = all_listings()
    with ThreadPoolExecutor(4) as pool:
        found = {str(car.listing_id): shown(seen) for car, seen in zip(cars, pool.map(look, cars), strict=True)}
    lines = ",\n".join(f"{json.dumps(number)}: {json.dumps(facts)}" for number, facts in found.items())
    PHOTOS_JSON.write_text(f"{{\n{lines}\n}}\n")
    print(sum("color" in facts for facts in found.values()), "colours and", sum("body_type" in f for f in found.values()), "body types")
