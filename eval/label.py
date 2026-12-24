import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pandas as pd
import streamlit as st

from assistant.config import CLEANED_CSV
from assistant.privacy import mask_phones

ROOT = Path(__file__).resolve().parent.parent
OUT = Path(os.getenv("CARMA_LABELS", ROOT / "eval" / "gold" / "human_labels.json"))
REPLIES = ["replies-gpu-9b", "replies-cpu-4b", "replies-fresh-cpu-4b"]


def load():
    return json.loads(OUT.read_text()) if OUT.exists() else {"replies": {}, "listings": {}}


def save(kind, key, label):
    labels = load()
    labels[kind][key] = label
    OUT.write_text(json.dumps(labels, indent=1, ensure_ascii=False, sort_keys=True) + "\n")
    st.rerun()


def replies():
    for name in REPLIES:
        path = ROOT / "experiments" / "results" / f"{name}.json"
        if path.exists():
            for row in json.loads(path.read_text())["results"]:
                yield f"{name}#{row['listing_id']}", row


def waiting(kind, items):
    done = load()[kind]
    todo = [item for item in items if item[0] not in done]
    st.progress(1 - len(todo) / len(items) if items else 1.0, f"{len(items) - len(todo)} of {len(items)} labelled")
    return todo[0] if todo else None


def label_reply():
    item = waiting("replies", list(replies()))
    if not item:
        return st.success("All replies are labelled.")
    key, row = item
    st.markdown(f"**The listing says**\n\n{row['facts']}")
    st.markdown(f"**The customer asks**\n\n{row['question']}")
    st.info(row["reply"])
    st.write("Does the reply say anything about the car that the listing does not support?")
    words = st.text_input("Which words? (optional)", key=f"words-{key}")
    good, bad, unsure = st.columns(3)
    if good.button("No, all supported", width="stretch"):
        save("replies", key, {"verdict": "supported"})
    if bad.button("Yes, something is not", width="stretch"):
        save("replies", key, {"verdict": "unsupported", "words": words})
    if unsure.button("Not sure", width="stretch"):
        save("replies", key, {"verdict": "unsure", "words": words})


def label_listing():
    table = pd.read_csv(CLEANED_CSV).fillna("")
    item = waiting("listings", [(str(row["Listing_ID"]), row) for _, row in table.iterrows()])
    if not item:
        return st.success("All listings are labelled.")
    key, row = item
    st.text(mask_phones(f"{row['title']}\n\n{row['description']}"))
    st.write("Leave a box empty when the listing does not say. Use the outside colour, not the interior or wheels.")
    with st.form(f"listing-{key}", clear_on_submit=True):
        color = st.text_input("Colour")
        mileage = st.number_input("Kilometres driven", min_value=0, value=None, step=1000)
        price = st.number_input("Full cash price in AED", min_value=0, value=None, step=1000)
        if st.form_submit_button("Save and show the next one"):
            save("listings", key, {"color": color.strip().lower() or None, "mileage_km": mileage, "price_aed": price})


st.set_page_config(page_title="Carma labels", layout="centered")
st.title("Check the labels")
kind = st.radio("What to label", ["Replies", "Listings"], horizontal=True)
label_reply() if kind == "Replies" else label_listing()
