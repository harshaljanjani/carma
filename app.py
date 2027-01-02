import json
import os
import uuid

import httpx
import streamlit as st

BACKEND = os.getenv("BACKEND_URL", "http://localhost:8000")
LOGO = "https://logosandtypes.com/wp-content/uploads/2020/07/dubizzle.svg"
USER_LOGO = "https://static.dubizzle.com/frontend-web/static-resources/assets/images/dubizzle-logo@2x.png"

st.set_page_config(page_title="Carma", page_icon=LOGO, layout="centered")


def load_css():
    path = os.path.join(os.path.dirname(__file__), "style.css")
    if os.path.exists(path):
        with open(path) as handle:
            st.markdown(f"<style>{handle.read()}</style>", unsafe_allow_html=True)


def request_token(path, payload=None):
    response = httpx.post(f"{BACKEND}/auth/{path}", json=payload, timeout=10)
    if response.status_code == 422:
        return None, "Use a name made of letters and a passcode of at least 8 characters."
    if response.is_error:
        return None, response.json()["detail"].capitalize() + "."
    return response.json()["token"], None


def sign_in(path):
    payload = {"name": st.session_state["name"].strip(), "passcode": st.session_state["passcode"]}
    try:
        token, problem = request_token(path, payload)
    except httpx.HTTPError:
        token, problem = None, f"I couldn't reach the backend at {BACKEND}."
    st.session_state["sign_in_problem"] = problem
    if token:
        start_conversation(token, payload["name"])


def start_conversation(token, name):
    st.session_state["token"] = token
    st.session_state["signed_in_as"] = name
    st.session_state["session_id"] = str(uuid.uuid4())
    st.session_state["messages"] = []


def stream_reply(payload, holder):
    headers = {"Authorization": f"Bearer {st.session_state['token']}"}
    with httpx.stream("POST", f"{BACKEND}/chat/stream", json=payload, headers=headers, timeout=120) as response:
        response.raise_for_status()
        for line in response.iter_lines():
            if not line:
                continue
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if event.get("type") == "token":
                yield event["text"]
            elif event.get("type") == "listings":
                holder["listings"] = event["listings"]
                with holder["cards"]:
                    render_cards(event["listings"])
            elif event.get("type") == "final":
                holder["listings"] = event.get("listings", [])
                holder["bookings"] = event.get("bookings", [])
                holder["degraded"] = event.get("degraded", False)
                holder["turn_id"] = event.get("turn_id")


def fmt_make(make):
    return make.upper() if make.lower() in {"bmw", "gmc", "mg"} else make.title()


def render_cards(listings):
    for listing in listings:
        title = f"{listing['year']} {fmt_make(listing['make'])} {listing['model'].title()}"
        chips = []
        if listing.get("color"):
            chips.append(listing["color"].title())
        if listing.get("mileage_km") is not None:
            chips.append(f"{listing['mileage_km']:,} km")
        if listing.get("price_aed"):
            chips.append(f"{listing['price_aed']:,} AED")
        label = f"{title}  ·  {'  ·  '.join(chips)}" if chips else title
        with st.expander(label):
            if listing.get("photo_url"):
                st.image(listing["photo_url"], width="stretch")
            if listing.get("summary"):
                st.markdown(listing["summary"])
            details = []
            if listing.get("trim") and listing["trim"] not in ("other", "standard"):
                details.append(f"**Trim:** {listing['trim'].title()}")
            if listing.get("color"):
                details.append(f"**Colour:** {listing['color'].title()}")
            if listing.get("body_type"):
                details.append(f"**Body type:** {listing['body_type'].upper()}")
            if listing.get("mileage_km") is not None:
                details.append(f"**Mileage:** {listing['mileage_km']:,} km")
            if listing.get("price_aed"):
                details.append(f"**Price:** {listing['price_aed']:,} AED")
            details.append(f"**Listing ID:** {listing['listing_id']}")
            st.markdown("  \n".join(details))


def render_note(degraded):
    if degraded:
        st.caption("The language model was unavailable, so this answer came from fixed rules.")


def rate(turn_id):
    thumb = st.session_state[f"rating-{turn_id}"]
    if thumb is not None:
        headers = {"Authorization": f"Bearer {st.session_state['token']}"}
        try:
            httpx.post(f"{BACKEND}/turns/{turn_id}/rating", json={"helpful": thumb == 1}, headers=headers, timeout=10)
        except httpx.HTTPError:
            st.toast("I couldn't save your rating.")


def render_rating(turn_id):
    if turn_id is not None:
        st.feedback("thumbs", key=f"rating-{turn_id}", on_change=rate, args=(turn_id,))


def render_bookings(bookings):
    if not bookings:
        return
    rows = [
        {"Car": b["car"], "When": b["when"], "Status": b["status"].capitalize()}
        for b in bookings
    ]
    st.table(rows)


load_css()

if "token" not in st.session_state:
    try:
        start_conversation(request_token("guest")[0], None)
    except httpx.HTTPError as exc:
        st.error(f"I couldn't reach the backend at {BACKEND}. Is it running? ({exc})")
        st.stop()

left, right = st.columns([5, 3])
with left:
    st.markdown(
        f'<div class="dz-header"><img src="{LOGO}" alt="Carma">'
        f'<div class="dz-title">Carma</div></div>',
        unsafe_allow_html=True,
    )
with right:
    with st.popover(st.session_state["signed_in_as"] or "Sign in", width="stretch"):
        st.text_input("Name", key="name")
        st.text_input("Passcode", key="passcode", type="password")
        st.button("Sign in", on_click=sign_in, args=("login",), width="stretch")
        st.button("Create account", on_click=sign_in, args=("register",), width="stretch")
        if st.session_state.get("sign_in_problem"):
            st.error(st.session_state["sign_in_problem"])

if not st.session_state.messages:
    st.markdown(
        '<div class="dz-hero"><h1>Find your next car with <b>Carma</b></h1>'
        "<p>Ask about our inventory or book a viewing. Sign in and I'll remember what you like.</p></div>",
        unsafe_allow_html=True,
    )

for message in st.session_state.messages:
    avatar = LOGO if message["role"] == "assistant" else USER_LOGO
    with st.chat_message(message["role"], avatar=avatar):
        st.markdown(message["content"])
        render_cards(message.get("listings", []))
        render_bookings(message.get("bookings", []))
        render_note(message.get("degraded"))
        render_rating(message.get("turn_id"))

prompt = st.chat_input("Ask about cars, or book a viewing...")
if prompt:
    st.session_state.messages.append({"role": "user", "content": prompt})
    with st.chat_message("user", avatar=USER_LOGO):
        st.markdown(prompt)
    with st.chat_message("assistant", avatar=LOGO):
        payload = {
            "session_id": st.session_state.session_id,
            "message": prompt,
        }
        words, cards = st.container(), st.container()
        holder = {"listings": [], "cards": cards}
        try:
            with words:
                reply = st.write_stream(stream_reply(payload, holder))
        except Exception as exc:
            reply = f"I couldn't reach the backend at {BACKEND}. Is it running? ({exc})"
            st.markdown(reply)
        render_bookings(holder.get("bookings", []))
        render_note(holder.get("degraded"))
        render_rating(holder.get("turn_id"))
    st.session_state.messages.append(
        {"role": "assistant", "content": reply, "listings": holder["listings"],
         "bookings": holder.get("bookings", []), "degraded": holder.get("degraded"), "turn_id": holder.get("turn_id")}
    )
