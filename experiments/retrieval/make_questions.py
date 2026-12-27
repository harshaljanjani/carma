import json
import re
import zlib

import duckdb

from experiments.manifest import ROOT
from pipelines.nhtsa import complaints, recalls

QUESTIONS = ROOT / "experiments" / "retrieval" / "questions.json"
CAMPAIGN = r"\b(\d{2}V-?\d{3})(?:000)?\b"
GIVES_AWAY = re.compile(
    r"recall|campaign|nhtsa|\d{2}v-?\d{3}|notif|letter|remedy|\bparts?\b|\bvin\b|dealer|manufacturer|not experienced|"
    r"mileage|repaired|diagnos|mechanic|reimburs|warranty|\bowns\b|investigation|bulletin|tsb|located at|\d{3}[-) ]+\d{3}|"
    r"e-?mail|corporate|appointment|waiting list|\d{5}",
    re.I,
)
SYMPTOM = re.compile(
    r"stall|fail|leak|smok|fire|burn|nois|sound|shak|jerk|vibrat|stuck|stick|lock|latch|steer|brak|air ?bag|light|lamp|"
    r"camera|screen|display|power|accelerat|shift|gear|transmission|engine|start|fuel|smell|odor|door|seat ?belt|wheel|tire|"
    r"suspension|axle|battery|charg|window|wiper|hood|trim|roll|crack|rust|corro|detach",
    re.I,
)
PER_CAMPAIGN = 2
WANTED = 600


def symptoms(text):
    sentences = re.split(r"(?<=[.!?])\s+", re.sub(r"\s+", " ", text))
    kept = [sentence for sentence in sentences if not GIVES_AWAY.search(sentence)]
    plain = re.sub(r"\bthe contact stated (?:that )?", "", " ".join(kept), flags=re.I)
    return plain.replace("The contact", "I").replace("the contact", "I").strip()


if __name__ == "__main__":
    conn = duckdb.connect()
    conn.execute("SET threads = 6; SET memory_limit = '10GB'")
    conn.execute(f"CREATE TABLE r AS {recalls(conn).sql_query()}")
    conn.execute(f"CREATE TABLE c AS {complaints(conn).sql_query()}")
    rows = conn.execute(f"""
        WITH cited AS (
            SELECT *, list_distinct(list_transform(regexp_extract_all(upper(text), '{CAMPAIGN}', 1),
                                                   lambda x: replace(x, '-', '') || '000')) AS ids FROM c
        )
        SELECT doc_id, make, model, year, text, ids[1] AS campaign,
               (SELECT count(DISTINCT campaign) FROM r WHERE r.make = cited.make AND r.model = cited.model
                AND r.year = cited.year) AS recalls_of_car
        FROM cited WHERE len(ids) = 1 AND EXISTS (
            SELECT 1 FROM r WHERE r.campaign = ids[1] AND r.make = cited.make AND r.model = cited.model AND r.year = cited.year
        ) ORDER BY hash(doc_id)
    """).fetchall()
    used, questions = {}, []
    for doc_id, make, model, year, text, campaign, recalls_of_car in rows:
        question = symptoms(text)
        if 60 <= len(question) <= 500 and SYMPTOM.search(question) and used.get(campaign, 0) < PER_CAMPAIGN:
            used[campaign] = used.get(campaign, 0) + 1
            questions.append({"complaint": doc_id, "make": make, "model": model, "year": year, "question": question,
                              "campaign": campaign, "recalls_of_car": recalls_of_car})
    print(len(rows), "complaints cite a recall of their car;", len(questions), "usable questions on", len(used), "recalls")
    for question in questions[:WANTED]:
        question["split"] = "tuning" if zlib.crc32(question["campaign"].encode()) % 3 == 0 else "test"
    QUESTIONS.write_text(json.dumps(questions[:WANTED], indent=1, ensure_ascii=False) + "\n")
