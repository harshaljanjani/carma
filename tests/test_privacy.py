import pytest

from assistant.privacy import MASK, mask_phones


@pytest.mark.parametrize(
    "text",
    ["+971 50 123 4567", "+97142223333", "0501234567", "050-123-4567", "04 222 3333", "00971501234567",
     "501234567", "٠٥٠١٢٣٤٥٦٧"],
)
def test_phone_numbers_are_masked(text):
    assert mask_phones(f"call {text} now") == f"call {MASK} now"


@pytest.mark.parametrize(
    "text", ["AED 54,500 only", "111,000 km", "18/05/2026", "2000 - 2499 cc", "2018 2019 2020", "price 1500000"]
)
def test_prices_mileage_and_dates_survive(text):
    assert mask_phones(text) == text
