"""Regional Indian festival calendar and weather-impact demand hints.

Provides practical forward-looking demand signals tailored for Indian kiranas,
supermarkets, and pharmacies (no US-only holiday assumptions).
"""

from __future__ import annotations

from datetime import date
from typing import Any

# Key pan-India & regional retail peak dates (2026–2027)
INDIA_FESTIVALS: list[dict[str, Any]] = [
    {"date": "2026-12-25", "name": "Christmas", "boost_hint": "Bakery, chocolates, beverages & gifting"},
    {"date": "2026-12-31", "name": "New Year's Eve", "boost_hint": "Snacks, cold drinks, dairy & party packs"},
    {"date": "2027-01-01", "name": "New Year's Day", "boost_hint": "Sweets, breakfast & family groceries"},
    {"date": "2027-01-14", "name": "Makar Sankranti / Pongal", "boost_hint": "Rice, jaggery, oil, milk & sweets"},
    {"date": "2027-01-26", "name": "Republic Day", "boost_hint": "Snacks, beverages & household essentials"},
    {"date": "2027-03-10", "name": "Eid ul-Fitr (approx.)", "boost_hint": "Dry fruits, vermicelli, milk, sugar & ghee"},
    {"date": "2027-03-22", "name": "Holi", "boost_hint": "Beverages, sweets, snacks & personal care"},
    {"date": "2027-04-07", "name": "Ugadi / Gudi Padwa", "boost_hint": "Festival staples, fruits, oil & sweets"},
    {"date": "2027-05-17", "name": "Eid ul-Adha (approx.)", "boost_hint": "Spices, rice, oil & fresh staples"},
    {"date": "2027-08-15", "name": "Independence Day", "boost_hint": "Sweets, drinks & quick snacks"},
    {"date": "2027-08-17", "name": "Raksha Bandhan", "boost_hint": "Chocolates, sweets & gift packs"},
    {"date": "2027-09-04", "name": "Ganesh Chaturthi", "boost_hint": "Sweets, flowers, dry fruits & milk"},
    {"date": "2027-09-12", "name": "Onam", "boost_hint": "Rice, coconut oil, dairy & vegetables"},
    {"date": "2027-10-10", "name": "Dussehra", "boost_hint": "Sweets, festive groceries & snacks"},
    {"date": "2027-10-29", "name": "Diwali", "boost_hint": "Oil, sugar, dry fruits, sweets & cleaning"},
]

WEATHER_PROFILES: dict[str, dict[str, Any]] = {
    "normal": {
        "label": "Clear / Normal",
        "demand_note": "Regular seasonal demand expected.",
        "categories": {},
        "multiplier": 1.0,
    },
    "rainy": {
        "label": "Rainy / Monsoon",
        "demand_note": "Expect higher demand for tea, snacks, bread & cold/flu care.",
        "categories": {"BEVERAGES": 1.15, "BAKERY": 1.10, "PHARMACY": 1.20},
        "multiplier": 1.05,
    },
    "hot": {
        "label": "Hot / Heatwave",
        "demand_note": "Expect higher demand for milk, beverages & hydration items.",
        "categories": {"BEVERAGES": 1.25, "DAIRY": 1.15, "PERSONAL_CARE": 1.10},
        "multiplier": 1.06,
    },
}


def get_upcoming_festivals(today: date | None = None, within_days: int = 30) -> list[dict[str, Any]]:
    ref = today or date.today()
    out: list[dict[str, Any]] = []
    for f in INDIA_FESTIVALS:
        f_date = date.fromisoformat(f["date"])
        diff = (f_date - ref).days
        if 0 <= diff <= within_days:
            out.append(
                {
                    "name": f["name"],
                    "date": f["date"],
                    "days_away": diff,
                    "boost_hint": f["boost_hint"],
                }
            )
    return sorted(out, key=lambda x: x["days_away"])


def get_weather_guidance(condition: str = "normal") -> dict[str, Any]:
    key = (condition or "normal").lower().strip()
    profile = WEATHER_PROFILES.get(key, WEATHER_PROFILES["normal"])
    return {
        "condition": key if key in WEATHER_PROFILES else "normal",
        "label": profile["label"],
        "demand_note": profile["demand_note"],
        "categories": profile["categories"],
    }
