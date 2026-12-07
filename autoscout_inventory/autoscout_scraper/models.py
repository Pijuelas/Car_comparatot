from dataclasses import dataclass, field, asdict
from typing import Any

@dataclass
class ScrapedListing:
    source_url: str
    portal: str = "autoscout24.de"
    external_id: str = ""
    title: str = ""
    make: str = ""
    model: str = ""
    trim: str = ""
    year: int | None = None
    registration: str = ""
    price_eur: float | None = None
    mileage_km: int | None = None
    fuel: str = ""
    transmission: str = ""
    power_kw: int | None = None
    power_hp: int | None = None
    body_type: str = ""
    color: str = ""
    engine_cc: int | None = None
    financing_available: bool | None = None
    financing_monthly_eur: float | None = None
    leasing_available: bool | None = None
    availability: str = ""
    seller_type: str = "unknown"
    seller_name: str = ""
    seller_address: str = ""
    seller_phone: str = ""
    seller_website: str = ""
    seller_rating: float | None = None
    seller_review_count: int | None = None
    seller_recommendation_percent: float | None = None
    sale_to_private: bool | None = None
    sale_to_trade: bool | None = None
    export_only: bool | None = None
    warranty: str = ""
    accident_history: str = ""
    service_history: str = ""
    previous_owners: int | None = None
    inspection_valid_until: str = ""
    declared_condition: str = ""
    description: str = ""
    raw_text: str = ""
    images: list[dict[str, Any]] = field(default_factory=list)
    equipment: list[dict[str, str]] = field(default_factory=list)
    history_items: list[dict[str, str]] = field(default_factory=list)
    sale_conditions: list[dict[str, str]] = field(default_factory=list)

    def to_dict(self):
        return asdict(self)
