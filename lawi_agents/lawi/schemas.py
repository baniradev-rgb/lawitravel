"""Strict tool schemas (Pydantic). Enums for countries, currencies and categories;
idempotency keys are required on anything that changes the world."""
from __future__ import annotations
from typing import Literal, Optional
from pydantic import BaseModel, Field

Country = Literal['KE', 'TZ', 'UG', 'RW', 'ZA', 'BW', 'ZM', 'ZW', 'NA']
Currency = Literal['USD', 'GBP', 'EUR', 'KES', 'ZAR', 'TZS', 'UGX', 'RWF', 'ZMW']
RateCategory = Literal['citizen', 'resident', 'non_resident']
Market = Literal['A', 'B', 'C']


class TripBrief(BaseModel):
    consent: bool = False
    language: str = 'en'
    traveler_type: Optional[str] = None
    purpose: Optional[str] = None
    interests: list[str] = []
    start_date: Optional[str] = None      # ISO date
    end_date: Optional[str] = None
    season: Optional[str] = None
    date_flex: Optional[str] = None
    adults: Optional[int] = Field(default=None, ge=1, le=40)
    children_ages: list[int] = []
    mobility_flags: list[str] = []
    elders: bool = False
    budget_pp: Optional[float] = Field(default=None, gt=0)
    currency: Optional[Currency] = None
    payment_pref: Optional[str] = None
    style: Optional[str] = None
    special_needs: Optional[str] = None   # never medical detail
    passports: list[str] = []
    residence: Optional[str] = None
    citizenship_in_destination: Optional[bool] = None
    contact_name: Optional[str] = None
    contact_email: Optional[str] = None
    contact_time: Optional[str] = None


def missing_fields(brief: dict) -> list[str]:
    """Required Trip Brief fields (Part 4 flow) that are still empty."""
    need = []
    if not brief.get('consent'): need.append('consent')
    if not brief.get('interests'): need.append('interests')
    if not (brief.get('start_date') or brief.get('season')): need.append('dates')
    if not brief.get('adults'): need.append('party')
    if not brief.get('budget_pp') or not brief.get('currency'): need.append('budget')
    if not brief.get('passports') or not brief.get('residence'): need.append('passports')
    if not brief.get('contact_name'): need.append('contact')
    return need


class SearchStaysInput(BaseModel):
    country: Country
    region: str
    check_in: Optional[str] = Field(default=None, description='ISO date YYYY-MM-DD')
    check_out: Optional[str] = None
    adults: int = Field(ge=1, le=40)
    children_ages: list[int] = []
    rate_category: RateCategory
    max_results: int = Field(default=5, le=10)


class BuildQuoteInput(BaseModel):
    itinerary_id: str
    currency: Currency
    fx_date: str
    market: Market


class CreateHoldInput(BaseModel):
    quote_id: str
    supplier_ref: str
    idempotency_key: str = Field(min_length=8)


class StartBookingInput(BaseModel):
    quote_id: str
    idempotency_key: str = Field(min_length=16)


class PaymentLinkInput(BaseModel):
    booking_id: str
    amount: float = Field(gt=0)
    currency: Currency
    idempotency_key: str = Field(min_length=8)


class FlightStatusInput(BaseModel):
    flight_no: str
    date: str


class EscalateInput(BaseModel):
    reason: str
    summary: str
