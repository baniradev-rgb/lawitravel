from typing import TypedDict, Annotated, Literal
from langgraph.graph.message import add_messages

MARKET_PERSONA = {'A': 'kito', 'B': 'kito', 'C': 'kito'}    # v9: Kito is the only active persona; Amani, Nia and Lelato are regional personas now

class LawiState(TypedDict, total=False):
    messages: Annotated[list, add_messages]
    market: Literal['A', 'B', 'C']
    persona: str
    phone: str
    language: str
    currency: str
    trip_brief: dict
    intake: dict          # {'cursor': step, 'asked': bool}
    awaiting_user: bool   # True when the graph is waiting for the traveler
    research: dict
    itinerary: dict       # the selected, validated variant
    itinerary_variants: list
    quote: dict
    approval: dict        # designer_approved, traveler_confirmed, ...
    booking: dict
    referral: dict        # referral mode: operator, lead id, consent
    trip: dict            # in-trip data: flights, country
    flags: list
    planner_hint: str
    replans: int
    next_agent: str
    audit: list
    # app-v8 additions
    active_persona: str            # kito | amani | nia | lelato | thandi (follows the destination being discussed)
    traveler_passport: str         # passport nationality, as the traveler said it (guidance only)
    flight_intent_detected: bool
    flight_query: dict             # parsed origin / destination / dates
    flight_response: str
    affiliate_url: str             # tracked Travelpayouts link
