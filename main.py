import json
from contextlib import asynccontextmanager
from threading import Thread
from typing import Annotated, List, Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.responses import StreamingResponse

from assistant import auth, booking, memory, telemetry
from assistant.agent import handle_chat, stream_chat, warm_up
from assistant.data import all_listings, car_name, get_listing
from assistant.retrieval import search
from assistant.schemas import (
    ChatRequest,
    ChatResponse,
    Credentials,
    Decision,
    FilterQuery,
    LeadRequest,
    Listing,
    Rating,
    TokenResponse,
    UserProfile,
    Viewing,
)


@asynccontextmanager
async def lifespan(app):
    Thread(target=warm_up, daemon=True).start()
    yield


app = FastAPI(title="Carma", version="0.2.0", lifespan=lifespan)


def current_user(authorization: Annotated[Optional[str], Header()] = None) -> auth.Identity:
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise HTTPException(status_code=401, detail="sign in first", headers={"WWW-Authenticate": "Bearer"})
    try:
        return auth.read_token(token)
    except auth.AuthError as exc:
        raise HTTPException(status_code=401, detail=str(exc), headers={"WWW-Authenticate": "Bearer"}) from exc


User = Annotated[auth.Identity, Depends(current_user)]


@app.get("/health")
def health():
    return {"status": "ok", "listings": len(all_listings())}


@app.get("/ready")
def ready():
    if not memory.reachable():
        raise HTTPException(status_code=503, detail="the database does not answer")
    return {"status": "ready"}


@app.post("/auth/guest", response_model=TokenResponse)
def guest():
    return TokenResponse(token=auth.issue_token(auth.new_guest()), guest=True)


@app.post("/auth/register", response_model=TokenResponse, status_code=201)
def register(credentials: Credentials):
    try:
        user_id = memory.create_account(credentials.name, auth.hash_passcode(credentials.passcode))
    except memory.NameTaken as exc:
        raise HTTPException(status_code=409, detail="that name is already registered; sign in instead") from exc
    return TokenResponse(token=auth.issue_token(auth.Identity(user_id, guest=False)), name=credentials.name)


@app.post("/auth/login", response_model=TokenResponse)
def login(credentials: Credentials):
    user_id, stored = memory.find_account(credentials.name)
    if not auth.check_passcode(credentials.passcode, stored):
        raise HTTPException(status_code=401, detail="name or passcode is wrong")
    return TokenResponse(token=auth.issue_token(auth.Identity(user_id, guest=False)), name=credentials.name)


@app.post("/chat", response_model=ChatResponse)
def chat(request: ChatRequest, user: User):
    try:
        return handle_chat(request.session_id, user.user_id, request.message)
    except memory.NotYours as exc:
        raise HTTPException(status_code=404, detail="conversation not found") from exc


@app.post("/chat/stream")
def chat_stream(request: ChatRequest, user: User):
    try:
        memory.load_session(request.session_id, user.user_id)
    except memory.NotYours as exc:
        raise HTTPException(status_code=404, detail="conversation not found") from exc

    def events():
        for event in stream_chat(request.session_id, user.user_id, request.message):
            yield json.dumps(event) + "\n"

    return StreamingResponse(events(), media_type="application/x-ndjson")


@app.get("/inventory", response_model=List[Listing])
def inventory(
    make: Annotated[Optional[List[str]], Query()] = None,
    model: Annotated[Optional[List[str]], Query()] = None,
    color: Annotated[Optional[List[str]], Query()] = None,
    body_type: Annotated[Optional[List[str]], Query()] = None,
    year_min: Optional[int] = None,
    year_max: Optional[int] = None,
    mileage_max: Optional[int] = None,
    q: Optional[str] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
):
    query = FilterQuery(
        make=make or [],
        model=model or [],
        color=color or [],
        body_type=body_type or [],
        year_min=year_min,
        year_max=year_max,
        mileage_max=mileage_max,
        keywords=[q] if q else [],
    )
    return search(query, limit=limit)


@app.get("/inventory/{listing_id}", response_model=Listing)
def inventory_item(listing_id: int):
    listing = get_listing(listing_id)
    if listing is None:
        raise HTTPException(status_code=404, detail="listing not found")
    return listing


@app.post("/leads", status_code=201)
def create_lead(lead: LeadRequest, user: User):
    if get_listing(lead.listing_id) is None:
        raise HTTPException(status_code=404, detail="listing not found")
    try:
        start = booking.resolve(lead.date, lead.time)
        booking_id = memory.create_booking(
            user.user_id, lead.listing_id, start, lead.budget_aed, lead.requirements
        )
    except booking.SlotError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except memory.SlotTaken as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if lead.budget_aed:
        memory.update_user(user.user_id, budget_aed=lead.budget_aed)
    memory.add_liked(user.user_id, lead.listing_id)
    return {"status": "recorded", "id": booking_id}


def staff_only(x_staff_key: Annotated[Optional[str], Header()] = None):
    if not auth.is_staff(x_staff_key):
        raise HTTPException(status_code=403, detail="staff only")


@app.get("/staff/viewings", response_model=List[Viewing], dependencies=[Depends(staff_only)])
def viewings_to_decide():
    return [
        row | {"car": car_name(row["listing_id"]), "when": booking.describe(row["starts_at"])}
        for row in memory.viewings_to_decide()
    ]


@app.post("/staff/viewings/{booking_id}", dependencies=[Depends(staff_only)])
def decide_viewing(booking_id: int, choice: Decision):
    try:
        memory.decide(booking_id, choice.decision, choice.reason)
    except memory.NoSuchViewing as exc:
        raise HTTPException(status_code=404, detail="viewing not found") from exc
    except memory.AlreadyDecided as exc:
        raise HTTPException(status_code=409, detail=f"this viewing is already {exc}") from exc
    return {"status": choice.decision}


@app.get("/leads.csv", dependencies=[Depends(staff_only)])
def export_leads():
    return StreamingResponse(booking.export_csv(), media_type="text/csv")


@app.get("/users/me", response_model=UserProfile)
def user_profile(user: User):
    return memory.get_profile(user.user_id)


@app.post("/turns/{turn_id}/rating", status_code=204)
def rate(turn_id: int, rating: Rating, user: User):
    if not memory.rate_turn(user.user_id, turn_id, rating.helpful):
        raise HTTPException(status_code=404, detail="reply not found")
    telemetry.exporter().rated(rating.helpful)


@app.delete("/users/me", status_code=204)
def delete_me(user: User):
    memory.delete_user(user.user_id)
