"""
Lawi Travel - Flight Logistics Sub-Agent Node (lawi_agents/flight_agent.py)

LangGraph specialized sub-agent for long-haul international flights,
transit visa safety checks, affiliate booking link generation, and
internal safari bush flight luggage policy enforcement.
"""

import os
import re
import logging
from typing import Dict, Any, List, Optional, TypedDict
import httpx

# Import database helpers
try:
    from db_helpers import db_get_airlines, db_get_airport_transfers, execute_query
except ImportError:
    db_get_airlines = None
    db_get_airport_transfers = None
    execute_query = None

logger = logging.getLogger("lawi_backend.flight_agent")

TRAVELPAYOUTS_TOKEN = os.getenv("TRAVELPAYOUTS_TOKEN")
TRAVELPAYOUTS_MARKER = os.getenv("TRAVELPAYOUTS_MARKER", "123456")

# ------------------------------------------------------------------------------
# 1. State Definition
# ------------------------------------------------------------------------------
class FlightAgentState(TypedDict, total=False):
    messages: List[Dict[str, Any]]
    active_persona: str
    thread_id: str
    traveler_passport: Optional[str]
    flight_intent_detected: bool
    flight_query: Optional[Dict[str, Any]]
    flight_response: Optional[str]
    affiliate_url: Optional[str]
    transit_warning: Optional[str]
    bush_flight_alert: Optional[str]

# ------------------------------------------------------------------------------
# 2. Domain Data & Helper Functions
# ------------------------------------------------------------------------------
TRANSIT_VISA_REQUIREMENTS = {
    "LHR": {
        "hub_name": "London Heathrow (UK)",
        "datv_required_passports": ["India", "Nigeria", "Ghana", "Pakistan", "Bangladesh", "Egypt"],
        "notes": "Direct Airside Transit Visa (DATV) required for non-exempt passport holders transferring through London Heathrow, even if remaining airside."
    },
    "FRA": {
        "hub_name": "Frankfurt Airport (Germany / Schengen)",
        "datv_required_passports": ["Nigeria", "Ghana", "Ethiopia", "Eritrea", "Afghanistan", "Somalia"],
        "notes": "Airport Transit Visa required for Schengen airside transits for specific nationalities unless holding valid US/UK/Schengen visa or residence permit."
    },
    "DXB": {
        "hub_name": "Dubai International (UAE)",
        "datv_required_passports": [],
        "notes": "Most nationalities get 24-96h transit processing or visa-free airside layovers."
    },
    "ADD": {
        "hub_name": "Addis Ababa Bole (Ethiopia)",
        "datv_required_passports": [],
        "notes": "Seamless airside transit for Ethiopian Airlines connecting passengers; transit hotel provided for layovers > 8 hours."
    }
}

AIRPORT_IATA_MAP = {
    "nairobi": "NBO",
    "maasai mara": "WIL",
    "serengeti": "JRO",
    "zanzibar": "ZNZ",
    "cape town": "CPT",
    "johannesburg": "JNB",
    "accra": "ACC",
    "lagos": "LOS",
    "kigali": "KGL",
    "entebbe": "EBB",
    "victoria falls": "VFA",
    "new york": "JFK",
    "jfk": "JFK",
    "london": "LHR",
    "heathrow": "LHR"
}

def parse_flight_intent(text: str) -> Dict[str, Any]:
    """Extracts origin, destination, and travel context from message text."""
    lower = text.lower()
    origin = None
    destination = None
    
    for city, code in AIRPORT_IATA_MAP.items():
        if f"from {city}" in lower or f"out of {city}" in lower or f"leaving {city}" in lower:
            origin = code
        if f"to {city}" in lower or f"in {city}" in lower or f"visit {city}" in lower or f"fly {city}" in lower:
            destination = code

    # Fallback default routes
    if not origin and ("jfk" in lower or "new york" in lower or "us" in lower or "usa" in lower):
        origin = "JFK"
    elif not origin and ("london" in lower or "uk" in lower or "lhr" in lower):
        origin = "LHR"

    if not destination and ("nairobi" in lower or "mara" in lower or "kenya" in lower):
        destination = "NBO"
    elif not destination and ("cape town" in lower or "south africa" in lower):
        destination = "CPT"
    elif not destination and ("accra" in lower or "ghana" in lower):
        destination = "ACC"

    return {
        "origin": origin or "JFK",
        "destination": destination or "NBO",
        "raw_text": text
    }

async def fetch_travelpayouts_estimate(origin: str, destination: str) -> Optional[Dict[str, Any]]:
    """Queries Travelpayouts v2 latest cached prices endpoint."""
    if not TRAVELPAYOUTS_TOKEN:
        return None
    url = "https://api.travelpayouts.com/v2/prices/latest"
    params = {
        "origin": origin,
        "destination": destination,
        "currency": "usd",
        "period_type": "year",
        "page": 1,
        "limit": 1,
        "token": TRAVELPAYOUTS_TOKEN
    }
    async with httpx.AsyncClient() as client:
        try:
            res = await client.get(url, params=params, timeout=6.0)
            if res.status_code == 200:
                data = res.json()
                if data.get("success") and data.get("data"):
                    item = data["data"][0]
                    return {
                        "price_usd": item.get("value"),
                        "transfers": item.get("number_of_changes"),
                        "airline": item.get("gate"),
                        "depart_date": item.get("depart_date")
                    }
        except Exception as e:
            logger.error(f"Travelpayouts fetch error: {str(e)}")
    return None

def build_affiliate_search_url(origin: str, destination: str, depart_date: str = "2027-07-01") -> str:
    """Constructs a tracked Aviasales / Travelpayouts affiliate search deep-link."""
    date_str = depart_date.replace("-", "")[:8]
    raw_search = f"https://www.aviasales.com/search/{origin.upper()}{date_str}{destination.upper()}1"
    affiliate_link = f"https://tp.media/r?marker={TRAVELPAYOUTS_MARKER}&u={raw_search}"
    return affiliate_link

# ------------------------------------------------------------------------------
# 3. FlightLogisticsAgent Core Node Class
# ------------------------------------------------------------------------------
class FlightLogisticsAgent:
    """Specialized sub-agent node for international and domestic flight logistics."""

    @staticmethod
    def check_transit_visa_warnings(passport_country: Optional[str], route_hubs: List[str]) -> Optional[str]:
        """Checks for DATV / transit visa risks for layover airports."""
        if not passport_country:
            return "📌 *Transit Note*: If layovers pass through London Heathrow (LHR) or Frankfurt (FRA), verify if your passport nationality requires a Direct Airside Transit Visa (DATV)."
        
        warnings = []
        for hub in route_hubs:
            info = TRANSIT_VISA_REQUIREMENTS.get(hub)
            if info and passport_country.title() in info["datv_required_passports"]:
                warnings.append(f"⚠️ *Transit Visa Alert for {passport_country} Passport*: {info['notes']}")
        
        return "\n".join(warnings) if warnings else None

    @staticmethod
    def check_bush_flight_constraints(destination: str) -> Optional[str]:
        """Provides internal safari flight constraints (15kg duffel limit)."""
        dest_upper = destination.upper()
        if dest_upper in ["NBO", "WIL", "JRO", "ZNZ", "EBB", "KGL"]:
            return (
                "🎒 *Internal Safari Flight Luggage Rule*: Local bush carriers (Safarilink, Airkenya, Coastal Aviation) "
                "enforce a strict limit of **15kg (33 lbs) per passenger** in **soft-sided duffel bags** to fit inside aircraft luggage pods."
            )
        return None

    @classmethod
    async def process_flight_query(cls, state: FlightAgentState) -> Dict[str, Any]:
        """
        Main LangGraph node execution function.
        Processes flight query, fetches rates/links, evaluates safety warnings, and returns state update.
        """
        messages = state.get("messages", [])
        last_message = messages[-1]["text"] if messages else ""
        passport = state.get("traveler_passport")
        
        intent = parse_flight_intent(last_message)
        origin = intent["origin"]
        destination = intent["destination"]

        # 1. Fetch Travelpayouts live estimate or fall back to DB / defaults
        estimate = await fetch_travelpayouts_estimate(origin, destination)
        affiliate_url = build_affiliate_search_url(origin, destination)

        # 2. Check transit visa warnings
        suggested_hubs = ["LHR", "ADD", "DXB"] if origin in ["JFK", "LHR"] else ["ADD"]
        transit_warning = cls.check_transit_visa_warnings(passport, suggested_hubs)

        # 3. Check internal bush flight luggage rules
        bush_alert = cls.check_bush_flight_constraints(destination)

        # 4. Construct grounded response text
        price_str = f"${estimate['price_usd']} USD" if estimate else "$1,100 - $1,600 USD (indicative peak season)"
        
        response_text = (
            f"✈️ **Flight Logistics Advice ({origin} ➔ {destination})**:\n\n"
            f"• **Indicative Fares**: International long-haul rates start from **{price_str}**.\n"
            f"• **Recommended Carriers**: Direct options via Kenya Airways (JFK-NBO) or 1-stop connections via Ethiopian Airlines (ADD), Emirates (DXB), or Qatar Airways (DOH).\n"
            f"• **Live Availability**: Search live seats and real-time departure times here: [Search Flights Live]({affiliate_url})\n\n"
        )

        if transit_warning:
            response_text += f"{transit_warning}\n\n"
        if bush_alert:
            response_text += f"{bush_alert}\n\n"

        response_text += "_(Note: LawiTravel provides route guidance and referral links; flight tickets are issued directly by partner airlines/OTAs. Affiliate link included.)_"

        return {
            "flight_intent_detected": True,
            "flight_query": intent,
            "flight_response": response_text,
            "affiliate_url": affiliate_url,
            "transit_warning": transit_warning,
            "bush_flight_alert": bush_alert
        }

# ------------------------------------------------------------------------------
# 4. LangGraph Router Condition Function
# ------------------------------------------------------------------------------
def should_route_to_flight_agent(state: Dict[str, Any]) -> bool:
    """Conditional router rule: returns True if message contains flight keywords."""
    messages = state.get("messages", [])
    if not messages:
        return False
    
    last_text = (messages[-1].get("text") or "").lower()
    flight_keywords = [
        "flight", "airline", "airfare", "fly", "plane ticket", "layover", 
        "connecting flight", "terminal", "jfk", "lhr", "safarilink", "airkenya"
    ]
    return any(kw in last_text for kw in flight_keywords)

async def flight_agent_node(state: Dict[str, Any]) -> Dict[str, Any]:
    """LangGraph Runnable node handler function."""
    result = await FlightLogisticsAgent.process_flight_query(state)
    return {
        "messages": state.get("messages", []) + [{"sender": "FlightLogisticsAgent", "text": result["flight_response"]}],
        "flight_response": result["flight_response"],
        "affiliate_url": result["affiliate_url"]
    }
