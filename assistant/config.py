import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent

CLEANED_CSV = BASE_DIR / "cleaned_dataset.csv"
ENRICHED_JSON = BASE_DIR / "enriched_dataset.json"
RECALLS_JSON = BASE_DIR / "recalls.json"
PHOTOS_JSON = BASE_DIR / "photos.json"
LISTING_WORDS = BASE_DIR / "assistant" / "listing_words.txt"
DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://carma:carma@localhost:5432/carma")

MODELS_FILE = Path(os.getenv("CARMA_MODELS", str(BASE_DIR / "models.toml")))
LLM_PROVIDERS = [p.strip() for p in os.environ["LLM_PROVIDERS"].split(",")] if "LLM_PROVIDERS" in os.environ else None

BOOKING_DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]
ALL_DAYS = [d.lower() for d in BOOKING_DAYS] + ["sunday"]
BOOKING_OPEN_HOUR = 8
BOOKING_CLOSE_HOUR = 20

CURRENCY = "AED"
MAX_RESULTS = 5
