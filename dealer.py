import os

import httpx
import streamlit as st

BACKEND = os.getenv("BACKEND_URL", "http://localhost:8000")

st.set_page_config(page_title="Carma for dealers", layout="centered")


def call(method, path, **options):
    headers = {"X-Staff-Key": st.session_state.get("key", "")}
    return httpx.request(method, f"{BACKEND}/staff{path}", headers=headers, timeout=10, **options)


def decide(viewing, decision):
    reason = st.session_state.get(f"reason-{viewing['id']}") or None
    response = call("POST", f"/viewings/{viewing['id']}", json={"decision": decision, "reason": reason})
    if response.is_error:
        st.session_state["notice"] = response.json()["detail"].capitalize() + "."
    else:
        st.session_state["notice"] = f"{viewing['car']} on {viewing['when']}: {decision}. The customer will be told."


st.title("Viewings to decide")
st.text_input("Staff key", key="key", type="password")
if st.session_state.get("notice"):
    st.info(st.session_state.pop("notice"))
if st.session_state.get("key"):
    answer = call("GET", "/viewings")
    if answer.status_code == 403:
        st.error("That staff key is not valid.")
        st.stop()
    viewings = answer.json()
    if not viewings:
        st.write("Nothing is waiting.")
    for viewing in viewings:
        with st.container(border=True):
            st.markdown(f"**{viewing['car']}** on {viewing['when']}, for {viewing['name'] or 'a guest'}")
            if viewing["budget_aed"]:
                st.markdown(f"Budget: {viewing['budget_aed']:,} AED")
            if viewing["requirements"]:
                st.text(f"Wants: {viewing['requirements']}")
            st.text_input("Reason, if you decline", key=f"reason-{viewing['id']}", max_chars=300)
            yes, no = st.columns(2)
            yes.button("Confirm", key=f"yes-{viewing['id']}", on_click=decide, args=(viewing, "confirmed"), width="stretch")
            no.button("Decline", key=f"no-{viewing['id']}", on_click=decide, args=(viewing, "declined"), width="stretch")
