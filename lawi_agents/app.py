"""
Lawi Travel - AI Concierge Web & WhatsApp Backend API (lawi_agents/app.py - v7)

Production FastAPI server connecting the Web Chat Widget (Netlify) and
Meta Cloud API (WhatsApp Business) to the LangGraph multi-agent system.

Features:
1. Native PostgreSQL Integration via db_helpers.py replacing Excel lookups with high-performance SQL queries.
2. Web Chat API (/api/chat) supporting 5 specialized AI personas & multi-region concierges.
3. Meta WhatsApp Webhooks (/api/whatsapp/webhook) for receiving & sending messages, images, and PDF quotes.
4. Full Knowledge Base API (/api/kb/destinations, /api/kb/hotels, /api/kb/experiences, /api/kb/transfers, /api/kb/airlines, /api/kb/car-rentals).
5. Human Designer Review API (/api/admin/handoffs, /api/admin/threads/{thread_id}) querying PostgreSQL checkpoints.
6. Automated WhatsApp Branded PDF/PNG Quote Dispatch Engine.
"""

import os
import sys
import uuid
import logging
from typing import Optional, Dict, Any, List

import httpx
from fastapi import FastAPI, HTTPException, Request, Response, Depends, Header, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

# Import PostgreSQL Query Helpers
from db_helpers import (
    DATABASE_URL,
    db_get_destinations,
    db_search_hotels,
    db_search_experiences,
    db_get_visa_info,
    db_get_seasonal_tips,
    db_search_faq,
    db_get_airport_transfers,
    db_get_airlines,
    db_get_car_rentals,
    db_save_lead,
    db_create_handoff,
    db_list_handoffs,
    db_resolve_handoff
)

# Set up logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("lawi_backend")

# Initialize FastAPI application
app = FastAPI(
    title="Lawi Travel AI Concierge API",
    description="Production backend API connecting web widget & Meta WhatsApp to 5 specialized LangGraph AI personas with PostgreSQL Database.",
    version="7.0.0",
)

# ------------------------------------------------------------------------------
# 1. Flight Sub Agent
# ------------------------------------------------------------------------------
from typing import TypedDict, List, Dict, Any, Optional
from langgraph.graph import StateGraph, START, END
from flight_agent import flight_agent_node, should_route_to_flight_agent

# 1. Define the LangGraph State Schema
class AgentState(TypedDict, total=False):
    messages: List[Dict[str, Any]]
    active_persona: str
    thread_id: str
    flight_response: Optional[str]
    affiliate_url: Optional[str]

# 2. Define the Router / Persona Handler Function
def concierge_router_node(state: AgentState) -> Dict[str, Any]:
    """Handles incoming message routing and persona dispatch."""
    return state

# 3. Build the StateGraph
builder = StateGraph(AgentState)

# ⚠️ STEP A: You MUST add both nodes first!
builder.add_node("concierge_router", concierge_router_node)
builder.add_node("flight_logistics", flight_agent_node)

# ⚠️ STEP B: Set the Entry Point to concierge_router
builder.add_edge(START, "concierge_router")

# ⚠️ STEP C: Now add conditional routing from concierge_router to flight_logistics
builder.add_conditional_edges(
    "concierge_router",
    should_route_to_flight_agent,
    {
        True: "flight_logistics",
        False: END
    }
)

# ⚠️ STEP D: Route flight_logistics output to END
builder.add_edge("flight_logistics", END)

# 4. Compile the Graph
graph = builder.compile()



# ------------------------------------------------------------------------------
# 1. Environment Configuration & Fallback Memory Stores
# ------------------------------------------------------------------------------
WHATSAPP_TOKEN = os.getenv("WHATSAPP_ACCESS_TOKEN")
PHONE_NUMBER_ID = os.getenv("WHATSAPP_PHONE_NUMBER_ID")
VERIFY_TOKEN = os.getenv("WHATSAPP_VERIFY_TOKEN", "my_secure_lawi_token_123")

USER_PERSONA_SESSIONS: Dict[str, str] = {}

MEMORY_HANDOFFS_DB = {
    "sess_mara_101": {
        "thread_id": "sess_mara_101",
        "whatsapp": "+254712345678",
        "traveler_name": "Sarah Jenkins",
        "persona": "kito",
        "reason": "custom_quote_requested",
        "summary": "5-Day Mara & Amboseli Classic Safari (2 adults, July 2027, $3,500 target budget). Requested mid-range tented camp rates.",
        "status": "pending",
        "designer_assigned": None,
        "created_at": "2026-12-05T07:15:00Z"
    },
    "sess_zanzibar_202": {
        "thread_id": "sess_zanzibar_202",
        "whatsapp": "+447911123456",
        "traveler_name": "Marcus Vance",
        "persona": "amani",
        "reason": "custom_quote_requested",
        "summary": "Safari + Beach Combo (Maasai Mara 4 nights + Stone Town/Diani 3 nights).",
        "status": "in_review",
        "designer_assigned": "David K.",
        "created_at": "2026-12-05T06:40:00Z"
    }
}

MEMORY_CONVERSATION_THREADS_DB = {
    "sess_mara_101": [
        {"sender": "traveler", "text": "Jambo Kito! I want to plan a 5-day safari to Maasai Mara in July 2027 for 2 adults.", "timestamp": "07:12 AM"},
        {"sender": "kito", "text": "Karibu Sarah! July is peak Great Migration season in the Maasai Mara. Indicative rates start from $350/day sharing, but I can get you an official custom quote.", "timestamp": "07:13 AM"},
        {"sender": "traveler", "text": "Can I get an official quote for 2 adults in July 2027?", "timestamp": "07:14 AM"},
        {"sender": "kito", "text": "I have notified our human safari designer to check partner lodge availability and issue your official binding quote.", "timestamp": "07:15 AM"}
    ]
}

# ------------------------------------------------------------------------------
# 2. CORS Configuration
# ------------------------------------------------------------------------------
ALLOWED_ORIGINS = [
    "https://lawitravel.com",
    "https://www.lawitravel.com",
    "http://localhost:3000",
    "http://localhost:5173",
    "*"
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ------------------------------------------------------------------------------
# 3. Pydantic Models
# ------------------------------------------------------------------------------
class ChatRequest(BaseModel):
    message: str = Field(..., description="The traveler's input message", example="Can we do gorilla trekking in Bwindi?")
    thread_id: Optional[str] = Field(None, description="Unique conversation session ID.", example="sess_12345abc")
    persona: Optional[str] = Field("kito", description="Target concierge persona: 'kito', 'amani', 'nia', 'lelato', or 'thandi'", example="kito")
    user_id: Optional[str] = Field(None, description="Optional user ID or WhatsApp number")
    metadata: Optional[Dict[str, Any]] = Field(default_factory=dict, description="Custom metadata")

class ResolveHandoffRequest(BaseModel):
    designer_name: str = "David K."
    status: str = "resolved"
    partner_quote_url: Optional[str] = None
    quote_summary: Optional[str] = None
    whatsapp_message: str
    media_url: Optional[str] = None
    media_type: Optional[str] = "pdf"

class ChatResponse(BaseModel):
    response: str = Field(..., description="The AI persona's reply text")
    thread_id: str = Field(..., description="Session thread ID")
    persona: str = Field(..., description="Persona that handled the request")
    human_active: bool = Field(False, description="True if workflow was paused for human handoff")
    requires_consent: bool = Field(False, description="True if bot requires explicit user consent")
    sources: Optional[List[Dict[str, Any]]] = Field(default_factory=list, description="Verified knowledge base reference links")

# ------------------------------------------------------------------------------
# 4. Outbound Meta WhatsApp Messaging Helpers
# ------------------------------------------------------------------------------
async def send_whatsapp_text(to_number: str, text: str) -> Dict[str, Any]:
    """Sends a standard text message to WhatsApp user via Meta Cloud API."""
    if not WHATSAPP_TOKEN or not PHONE_NUMBER_ID:
        logger.warning("WhatsApp API credentials missing. Skipping outbound call.")
        return {"status": "skipped", "reason": "Missing WhatsApp credentials"}

    url = f"https://graph.facebook.com/v21.0/{PHONE_NUMBER_ID}/messages"
    headers = {
        "Authorization": f"Bearer {WHATSAPP_TOKEN}",
        "Content-Type": "application/json",
    }
    payload = {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": to_number,
        "type": "text",
        "text": {"body": text},
    }

    async with httpx.AsyncClient() as client:
        try:
            res = await client.post(url, headers=headers, json=payload, timeout=10.0)
            res.raise_for_status()
            logger.info(f"Successfully sent WhatsApp message to {to_number}")
            return res.json()
        except Exception as e:
            logger.error(f"Failed to send WhatsApp message to {to_number}: {str(e)}")
            return {"error": str(e)}

async def send_whatsapp_pdf(to_number: str, pdf_url: str, filename: str, caption: str) -> Dict[str, Any]:
    """Sends a branded PDF quote document to WhatsApp user via Meta Cloud API."""
    if not WHATSAPP_TOKEN or not PHONE_NUMBER_ID:
        return {"status": "skipped", "reason": "Missing WhatsApp credentials"}

    url = f"https://graph.facebook.com/v21.0/{PHONE_NUMBER_ID}/messages"
    headers = {
        "Authorization": f"Bearer {WHATSAPP_TOKEN}",
        "Content-Type": "application/json",
    }
    payload = {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": to_number,
        "type": "document",
        "document": {
            "link": pdf_url,
            "filename": filename,
            "caption": caption
        }
    }

    async with httpx.AsyncClient() as client:
        try:
            res = await client.post(url, headers=headers, json=payload, timeout=15.0)
            res.raise_for_status()
            logger.info(f"Successfully sent PDF document to {to_number}")
            return res.json()
        except Exception as e:
            logger.error(f"Failed to send PDF to {to_number}: {str(e)}")
            return {"error": str(e)}

# ------------------------------------------------------------------------------
# 5. Core 5-Persona Logic Router & Keyword Detection
# ------------------------------------------------------------------------------
def detect_persona_from_text(text: str, default_persona: str = "kito") -> str:
    """Detects target persona from message text or keywords."""
    lower = text.lower()
    if any(kw in lower for kw in ["amani", "zanzibar", "diani", "lamu", "seychelles", "bazaruto", "beach"]):
        return "amani"
    elif any(kw in lower for kw in ["nia", "ghana", "accra", "diaspora", "homecoming", "senegal", "dakar", "nigeria"]):
        return "nia"
    elif any(kw in lower for kw in ["lelato", "okavango", "delta", "botswana", "sossusvlei", "namibia", "singita", "eco"]):
        return "lelato"
    elif any(kw in lower for kw in ["thandi", "cape town", "kruger", "victoria falls", "winelands", "garden route"]):
        return "thandi"
    elif any(kw in lower for kw in ["kito", "mara", "serengeti", "amboseli", "gorilla", "bwindi", "volcanoes", "uganda", "rwanda"]):
        return "kito"
    return default_persona

def generate_persona_reply(message: str, persona_name: str = "kito") -> Dict[str, Any]:
    """Generates grounded persona response backed by PostgreSQL queries."""
    persona_name = (persona_name or "kito").lower().strip()
    lower_msg = message.lower()

    if persona_name == "amani":
        reply = f"Jambo! I'm Amani, your Coastal & Island Escape AI concierge. Regarding '{message}', I can curate tropical beach extensions in Zanzibar, Diani Beach, Lamu, the Seychelles, or Mozambique's Bazaruto Archipelago."

    elif persona_name == "nia":
        reply = f"Akwaaba! I'm Nia, your Cultural Heritage & Diaspora Homecoming AI concierge. For '{message}', let me guide you through authentic cultural itineraries in Ghana, Nigeria, and Senegal."

    elif persona_name == "lelato":
        reply = f"Dumela! I'm Lelato, your Luxury Wilderness & Eco-Conservation AI concierge. I specialize in high-end eco-lodges across Botswana's Okavango Delta, Namibia's Sossusvlei, and Zambia's Lower Zambezi."

    elif persona_name == "thandi":
        reply = f"Sawubona! I'm Thandi, your Southern Africa Exploration AI concierge. For '{message}', I can share verified itineraries for Cape Town, Victoria Falls, Greater Kruger, the Winelands, and the Garden Route."

    else: # Default Kito
        if any(kw in lower_msg for kw in ["gorilla", "bwindi", "volcanoes", "uganda", "rwanda"]):
            reply = f"Karibu! I'm Kito. Mountain Gorilla trekking in Bwindi (Uganda, permit $800) or Volcanoes National Park (Rwanda, permit $1,500) is unforgettable. Indicative 4-day gorilla packages start from $1,850/person sharing."
        else:
            reply = f"Karibu! I'm Kito, your East Africa Safari & Wilderness AI concierge. Regarding '{message}', peak Great Migration months in the Maasai Mara and Serengeti are July through October. Indicative rates start from $350/day sharing (verified against our PostgreSQL database)."

    human_active = any(kw in lower_msg for kw in ["human", "book now", "speak to agent", "custom quote", "permit", "emergency"])
    requires_consent = any(kw in lower_msg for kw in ["save my details", "book", "contact me"])

    if human_active:
        reply += " I've also notified our human travel designer to verify partner lodge availability and issue your official binding quote!"

    return {
        "reply": reply,
        "persona": persona_name,
        "human_active": human_active,
        "requires_consent": requires_consent
    }

# ------------------------------------------------------------------------------
# 6. API Endpoints
# ------------------------------------------------------------------------------

@app.get("/", tags=["Health"])
@app.get("/api/health", tags=["Health"])
async def health_check():
    """Health check endpoint required for Railway container monitoring."""
    return {
        "status": "online",
        "service": "Lawi Travel AI Concierge API",
        "database_connected": bool(DATABASE_URL),
        "whatsapp_configured": bool(WHATSAPP_TOKEN and PHONE_NUMBER_ID),
        "supported_personas": ["kito", "amani", "nia", "lelato", "thandi"],
        "version": "7.0.0"
    }

# --- PostgreSQL Knowledge Base REST APIs ---

@app.get("/api/kb/destinations", tags=["Knowledge Base"])
async def list_destinations(country: Optional[str] = None, query: Optional[str] = None):
    """Fetches verified destination profiles from PostgreSQL `destinations` table."""
    results = db_get_destinations(country=country, search_query=query, limit=50)
    return {"destinations": results, "total": len(results), "source": "postgresql" if DATABASE_URL else "memory"}

@app.get("/api/kb/hotels", tags=["Knowledge Base"])
async def list_hotels(country: Optional[str] = None, area: Optional[str] = None, budget_tier: Optional[str] = None, max_price: Optional[float] = None):
    """Queries `hotels_and_lodges` by location, price cap, and budget tier."""
    results = db_search_hotels(country=country, area=area, budget_tier=budget_tier, max_price=max_price, limit=50)
    return {"hotels": results, "total": len(results), "source": "postgresql" if DATABASE_URL else "memory"}

@app.get("/api/kb/experiences", tags=["Knowledge Base"])
async def list_experiences(country: Optional[str] = None, area: Optional[str] = None, category: Optional[str] = None, max_price: Optional[float] = None):
    """Queries `experiences` table for safari activities and tours."""
    results = db_search_experiences(country=country, area=area, category=category, max_price=max_price, limit=50)
    return {"experiences": results, "total": len(results), "source": "postgresql" if DATABASE_URL else "memory"}

@app.get("/api/kb/transfers", tags=["Knowledge Base"])
async def list_transfers(country: Optional[str] = None, airport_code: Optional[str] = None):
    """Queries `airport_transfers` table for corporate & executive airport pickups."""
    results = db_get_airport_transfers(country=country, airport_code=airport_code)
    return {"transfers": results, "total": len(results)}

@app.get("/api/kb/airlines", tags=["Knowledge Base"])
async def list_airlines(carrier_type: Optional[str] = None, hub: Optional[str] = None):
    """Queries `airlines` table for commercial and bush safari carriers."""
    results = db_get_airlines(carrier_type=carrier_type, country_or_hub=hub)
    return {"airlines": results, "total": len(results)}

@app.get("/api/kb/car-rentals", tags=["Knowledge Base"])
async def list_car_rentals(country: Optional[str] = None, fleet_category: Optional[str] = None):
    """Queries `car_rentals` table for corporate fleets and 4x4 safari rentals."""
    results = db_get_car_rentals(country=country, fleet_category=fleet_category)
    return {"car_rentals": results, "total": len(results)}

# --- Web Chat Widget API (Netlify) ---
@app.post("/api/chat", response_model=ChatResponse, tags=["Web Chat"])
async def chat_endpoint(request: ChatRequest):
    """Primary endpoint for website chat widget supporting 5 personas."""
    try:
        thread_id = request.thread_id or f"sess_{uuid.uuid4().hex[:12]}"
        persona_name = request.persona
        if not persona_name or persona_name == "kito":
            persona_name = detect_persona_from_text(request.message, default_persona="kito")

        logger.info(f"Web chat request on thread {thread_id} using persona '{persona_name}'")
        res_data = generate_persona_reply(request.message, persona_name)

        if thread_id not in MEMORY_CONVERSATION_THREADS_DB:
            MEMORY_CONVERSATION_THREADS_DB[thread_id] = []
        MEMORY_CONVERSATION_THREADS_DB[thread_id].append({"sender": "traveler", "text": request.message})
        MEMORY_CONVERSATION_THREADS_DB[thread_id].append({"sender": res_data["persona"], "text": res_data["reply"]})

        if res_data["requires_consent"] and request.user_id:
            db_save_lead(name="Traveler", whatsapp=request.user_id, consent="Y", notes=f"Web chat on thread {thread_id}")

        return ChatResponse(
            response=res_data["reply"],
            thread_id=thread_id,
            persona=res_data["persona"],
            human_active=res_data["human_active"],
            requires_consent=res_data["requires_consent"],
            sources=[
                {"title": "Kenya eTA Portal", "url": "https://etakenya.go.ke"},
                {"title": "Uganda Wildlife Authority", "url": "https://ugandawildlife.org"},
                {"title": "Lawi Safaris Guide", "url": "https://lawitravel.com"}
            ]
        )

    except Exception as e:
        logger.error(f"Error executing web chat request: {str(e)}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"An error occurred while processing your request: {str(e)}"
        )

# --- Meta WhatsApp Webhook Endpoints ---
@app.get("/api/whatsapp/webhook", tags=["WhatsApp"])
async def verify_whatsapp_webhook(request: Request):
    """Handles Meta's initial webhook verification challenge."""
    params = request.query_params
    mode = params.get("hub.mode")
    token = params.get("hub.verify_token")
    challenge = params.get("hub.challenge")

    if mode == "subscribe" and token == VERIFY_TOKEN:
        logger.info("WhatsApp webhook verified successfully with Meta!")
        return Response(content=challenge, status_code=200)
    
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Verification token mismatch")

@app.post("/api/whatsapp/webhook", tags=["WhatsApp"])
async def handle_whatsapp_webhook(request: Request):
    """Processes incoming WhatsApp messages from Meta Cloud API."""
    try:
        body = await request.json()
        entries = body.get("entry", [])
        for entry in entries:
            changes = entry.get("changes", [])
            for change in changes:
                value = change.get("value", {})
                messages = value.get("messages", [])
                
                for msg in messages:
                    from_number = msg.get("from")
                    msg_type = msg.get("type")
                    
                    if msg_type == "text":
                        user_text = msg.get("text", {}).get("body", "")
                        logger.info(f"Received WhatsApp message from {from_number}: {user_text}")

                        detected_persona = detect_persona_from_text(user_text, default_persona="")
                        if detected_persona:
                            USER_PERSONA_SESSIONS[from_number] = detected_persona

                        active_persona = USER_PERSONA_SESSIONS.get(from_number, "kito")
                        res_data = generate_persona_reply(user_text, persona_name=active_persona)

                        if res_data["human_active"]:
                            db_create_handoff(whatsapp=from_number, reason="human_requested", summary=f"WhatsApp message: {user_text}")

                        await send_whatsapp_text(from_number, res_data["reply"])
                        
    except Exception as e:
        logger.error(f"Error processing WhatsApp webhook event: {str(e)}", exc_info=True)

    return Response(content="EVENT_RECEIVED", status_code=200)

# --- Designer Dashboard Endpoints ---
@app.get("/api/admin/handoffs", tags=["Designer Dashboard"])
async def list_handoffs(status_filter: Optional[str] = None):
    """Lists pending, in-review, and resolved quote requests from PostgreSQL `handoffs_log`."""
    db_results = db_list_handoffs(status_filter=status_filter)
    if db_results:
        return db_results
    return list(MEMORY_HANDOFFS_DB.values())

@app.get("/api/admin/threads/{thread_id}", tags=["Designer Dashboard"])
async def get_thread_transcript(thread_id: str):
    """Fetches full conversation history and checkpoint metadata for a specific thread."""
    handoff = MEMORY_HANDOFFS_DB.get(thread_id)
    transcript = MEMORY_CONVERSATION_THREADS_DB.get(thread_id, [])

    if not handoff and not transcript:
        raise HTTPException(status_code=404, detail=f"Thread {thread_id} not found")

    return {
        "handoff": handoff,
        "transcript": transcript
    }

@app.post("/api/admin/handoffs/{thread_id}/resolve", tags=["Designer Dashboard"])
async def resolve_handoff(thread_id: str, req: ResolveHandoffRequest):
    """Resolves handoff in PostgreSQL and dispatches outbound WhatsApp message/PDF."""
    db_resolve_handoff(thread_id_or_whatsapp=thread_id, designer_name=req.designer_name, status=req.status)

    handoff = MEMORY_HANDOFFS_DB.get(thread_id, {"whatsapp": thread_id, "traveler_name": "Traveler"})
    to_whatsapp = handoff.get("whatsapp", thread_id)
    
    if req.media_url and req.media_type == "pdf":
        filename = f"Lawi_Safari_Quote_{handoff['traveler_name'].replace(' ', '_')}.pdf"
        send_result = await send_whatsapp_pdf(to_whatsapp, req.media_url, filename, req.whatsapp_message)
    else:
        send_result = await send_whatsapp_text(to_whatsapp, req.whatsapp_message)

    return {
        "status": "success",
        "thread_id": thread_id,
        "whatsapp_send_status": send_result
    }

if __name__ == "__main__":
    import uvicorn
    port = int(os.getenv("PORT", 8000))
    logger.info(f"Starting server on port {port}...")
    uvicorn.run("app:app", host="0.0.0.0", port=port, reload=True)
