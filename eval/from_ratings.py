import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from assistant import db
from assistant.privacy import mask_phones

OUT = Path(__file__).with_name("candidates.json")

if __name__ == "__main__":
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT t.id, t.intent, t.release, t.dropped, s.state->'history' AS history FROM turns t JOIN sessions s USING (session_id) "
            "WHERE t.helpful IS FALSE ORDER BY t.id"
        ).fetchall()
    cases = [
        {"turn": row["id"], "release": row["release"], "intent": row["intent"], "dropped": row["dropped"],
         "conversation": [turn | {"content": mask_phones(turn["content"])} for turn in row["history"]],
         "right_answer": None, "written_by": None}
        for row in rows
    ]
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else OUT
    out.write_text(json.dumps(cases, indent=1, ensure_ascii=False) + "\n")
    print(f"{len(cases)} conversations to review in {out}; a person writes each right answer before it becomes a test")
