import datetime
from typing import List, Literal, Optional

from pydantic import BaseModel, Field


class IntentClassification(BaseModel):
    intent: Literal["chitchat", "inventory_query", "booking_lead", "manage_bookings", "out_of_scope"]
    refusal_category: Optional[
        Literal["competitor", "other_platform", "code_writing", "non_automotive", "history"]
    ] = None
    referenced_entity: Optional[str] = None
    user_name: Optional[str] = None


class FilterQuery(BaseModel):
    make: List[str] = Field(default_factory=list)
    model: List[str] = Field(default_factory=list)
    color: List[str] = Field(default_factory=list)
    body_type: List[str] = Field(default_factory=list)
    exclude_make: List[str] = Field(default_factory=list)
    exclude_model: List[str] = Field(default_factory=list)
    exclude_color: List[str] = Field(default_factory=list)
    exclude_body_type: List[str] = Field(default_factory=list)
    year_min: Optional[int] = None
    year_max: Optional[int] = None
    mileage_max: Optional[int] = None
    keywords: List[str] = Field(default_factory=list)

    @property
    def has_filter(self):
        return any(value not in (None, []) for name, value in self if name != "keywords")


class EnrichedListing(BaseModel):
    listing_id: int = 0
    price_aed: Optional[int] = None
    price_is_estimate: bool = False
    mileage_km: Optional[int] = None
    color: Optional[str] = None
    body_type: Optional[str] = None
    spec: Optional[str] = None
    en_summary: str = ""


class BookingDetails(BaseModel):
    budget_aed: Optional[int] = None
    requirements: Optional[str] = None
    day: Optional[str] = None
    time: Optional[str] = None
    listing_id: Optional[int] = None
    name: Optional[str] = None


class Credentials(BaseModel):
    name: str = Field(min_length=1, max_length=60, pattern=r"^[^\W\d_][\w' \-]*$")
    passcode: str = Field(min_length=8, max_length=128)


class TokenResponse(BaseModel):
    token: str
    name: Optional[str] = None
    guest: bool = False


class ChatRequest(BaseModel):
    session_id: str = Field(min_length=8, max_length=64)
    message: str = Field(min_length=1, max_length=2000, pattern=r"\S")


class Listing(BaseModel):
    listing_id: int
    year: int
    make: str
    model: str
    trim: str
    title: str
    color: Optional[str] = None
    body_type: Optional[str] = None
    from_photo: List[str] = Field(default_factory=list, description="Facts read from the photo, not written by the dealer")
    mileage_km: Optional[int] = None
    price_aed: Optional[int] = None
    price_is_estimate: bool = False
    photo_url: Optional[str] = None
    summary: Optional[str] = None


class Booking(BaseModel):
    id: int
    listing_id: int
    car: str
    when: str
    status: str = "waiting for the dealer"


class Viewing(BaseModel):
    id: int
    listing_id: int
    car: str
    when: str
    name: Optional[str] = None
    budget_aed: Optional[int] = None
    requirements: Optional[str] = None


class Decision(BaseModel):
    decision: Literal["confirmed", "declined"]
    reason: Optional[str] = Field(default=None, max_length=300)


class Rating(BaseModel):
    helpful: bool


class CancelSelection(BaseModel):
    ids: List[int] = Field(default_factory=list)


class ChatResponse(BaseModel):
    reply: str
    intent: str
    listings: List[Listing] = Field(default_factory=list)
    bookings: List[Booking] = Field(default_factory=list)
    user: Optional[str] = None
    degraded: bool = Field(default=False, description="True when fixed rules stood in for the model")
    turn_id: Optional[int] = None


class LeadRequest(BaseModel):
    listing_id: int
    date: datetime.date
    time: datetime.time
    budget_aed: Optional[int] = Field(default=None, ge=0)
    requirements: Optional[str] = Field(default=None, max_length=1000)


class UserProfile(BaseModel):
    name: Optional[str] = None
    budget_aed: Optional[int] = None
    member_since: Optional[str] = None
    preferences: List[str] = Field(default_factory=list)
    liked_listings: List[int] = Field(default_factory=list)
    viewings: List[str] = Field(default_factory=list)
