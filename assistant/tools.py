from typing import List, Optional

from pydantic import BaseModel, Field

from . import recalls
from .data import car_name, get_listing, summary_text
from .retrieval import search
from .schemas import FilterQuery


class SearchCars(BaseModel):
    make: List[str] = Field(default_factory=list, description="makes, such as toyota")
    model: List[str] = Field(default_factory=list)
    color: List[str] = Field(default_factory=list)
    body_type: List[str] = Field(default_factory=list, description="suv, sedan, coupe, hatchback, pickup and so on")
    exclude_make: List[str] = Field(default_factory=list)
    exclude_color: List[str] = Field(default_factory=list)
    year_min: Optional[int] = None
    year_max: Optional[int] = None
    mileage_max: Optional[int] = Field(None, description="in km")


class CarDetails(BaseModel):
    listing_id: int


class CarRecalls(BaseModel):
    listing_id: int
    question: str = Field("", description="the fault or part the customer asked about, if any")


def facts(listing):
    stated = {"colour": listing.color, "body": listing.body_type, "mileage_km": listing.mileage_km, "price_aed": listing.price_aed}
    return {"listing_id": listing.listing_id, "car": car_name(listing.listing_id)} | {k: v for k, v in stated.items() if v is not None}


def search_cars(**wanted):
    asked = SearchCars(**wanted)
    query = FilterQuery(**asked.model_dump())
    if not query.has_filter:
        return {"error": "give at least one field to search by"}
    return {"cars": [facts(listing) for listing in search(query)]}


def car_details(listing_id):
    listing = get_listing(listing_id)
    if listing is None:
        return {"error": f"there is no listing {listing_id}"}
    return facts(listing) | {"listing_text": summary_text(listing_id)}


def car_recalls(listing_id, question=""):
    listing = get_listing(listing_id)
    if listing is None:
        return {"error": f"there is no listing {listing_id}"}
    return {"answer": recalls.answer(question, listing, car_name(listing.listing_id))}


READ_ONLY = {
    "search_cars": (
        "Search the cars in stock. Leave a field out when the customer did not ask for it.", SearchCars, search_cars,
    ),
    "car_details": ("Read everything the listing states about one car.", CarDetails, car_details),
    "car_recalls": ("Look up US safety recalls for one car.", CarRecalls, car_recalls),
}


def definition(name, description, arguments):
    return {"type": "function", "function": {
        "name": name, "description": description, "parameters": arguments.model_json_schema(),
    }}
