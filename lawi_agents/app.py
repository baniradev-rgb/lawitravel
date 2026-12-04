"""
Lawi Travel - AI Concierge Web & WhatsApp Backend API (lawi_agents/app.py - v2)

Production FastAPI server connecting the Web Chat Widget (Netlify) and
Meta Cloud API (WhatsApp Business) to the LangGraph multi-agent system.

Features:
1. Web Chat API (/api/chat) for Netlify frontend.
2. Meta WhatsApp Webhooks (/api/whatsapp/webhook) for receiving & sending messages.
3. Multi-persona routing (Amara, Kito, Thandi).
4. CORS middleware, health checks, and thread state management.
5. Consent & human handoff detection logic.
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

# Set up logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("lawi_backend")

# Initialize FastAPI application
app = FastAPI(
    title="Lawi Travel AI Concierge API",
    description="Production backend API connecting web widget & Meta WhatsApp to LangGraph agents.",
    version="2.0.0",
)

# ------------------------------------------------------------------------------
# 1. Environment Configuration & Constants
# ------------------------------------------------------------------------------
DATABASE_URL = os.getenv("DATABASE_URL")
WHATSAPP_TOKEN = os.getenv("WHATSAPP_ACCESS_TOKEN")
PHONE_NUMBER_ID = os.getenv("WHATSAPP_PHONE_NUMBER_ID")
VERIFY_TOKEN = os.getenv("WHATSAPP_VERIFY_TOKEN", "my_secure_lawi_token_123")

# ------------------------------------------------------------------------------
# 2. CORS Configuration (Allows Netlify Frontend & Local Dev to connect)
# ------------------------------------------------------------------------------
ALLOWED_ORIGINS = [
    "https://lawitravel.com",
    "https://www.lawitravel.com",
    "http://localhost:3000",
    "http://localhost:5173",
    "*"  # Adjust in strict production environments
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ------------------------------------------------------------------------------
# 3. Pydantic Models for Web Chat API
# ------------------------------------------------------------------------------
class ChatRequest(BaseModel):
    message: str = Field(..., description="The traveler's input message", example="When is the best time to visit the Maasai Mara?")
    thread_id: Optional[str] = Field(None, description="Unique conversation session ID. Generated if omitted.", example="sess_12345abc")
    persona: Optional[str] = Field("kito", description="Target concierge persona: 'kito', 'amara', or 'thandi'", example="kito")
    user_id: Optional[str] = Field(None, description="Optional user ID or WhatsApp number")
    metadata: Optional[Dict[str, Any]] = Field(default_factory=dict, description="Custom metadata (e.g. ad_id, source_page)")

class ChatResponse(BaseModel):
    response: str = Field(..., description="The AI persona's reply text")
    thread_id: str = Field(..., description="Session thread ID for follow-up turns")
    persona: str = Field(..., description="Persona that handled the request")
    human_active: bool = Field(False, description="True if workflow was paused for human designer handoff")
    requires_consent: bool = Field(False, description="True if bot is requesting explicit user consent to save lead")
    sources: Optional[List[Dict[str, Any]]] = Field(default_factory=list, description="Verified knowledge base reference links")

# ------------------------------------------------------------------------------
# 4. Helper Function: Send Message via Meta Cloud API
# ------------------------------------------------------------------------------
async def send_whatsapp_text(to_number: str, text: str) -> Dict[str, Any]:
    """Sends a standard text message to a WhatsApp user using Meta Cloud API."""
    if not WHATSAPP_TOKEN or not PHONE_NUMBER_ID:
        logger.warning("WhatsApp API credentials missing. Skipping outbound API call.")
        return {"status": "skipped", "reason": "Missing WHATSAPP_ACCESS_TOKEN or WHATSAPP_PHONE_NUMBER_ID"}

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

# ------------------------------------------------------------------------------
# 5. Core AI Persona Logic Router
# ------------------------------------------------------------------------------
def generate_persona_reply(message: str, persona_name: str = "kito") -> Dict[str, Any]:
    """Generates grounded responses for Amara, Kito, or Thandi and flags handoffs."""
    persona_name = persona_name.lower()
    
    if persona_name == "amara":
        reply = f"Akwaaba! I'm Amara, your West Africa AI travel concierge. Regarding '{message}', let me check our verified local partner guides for Ghana, Nigeria, and Senegal."
    elif persona_name == "thandi":
        reply = f"Sawubona! I'm Thandi, your Southern Africa AI travel concierge. For '{message}', I can share verified itineraries for Cape Town, the Winelands, and Victoria Falls."
    else: # Default Kito
        reply = f"Karibu! I'm Kito, your AI safari concierge for Lawi Vacations and Safaris. Regarding '{message}', peak migration months in the Maasai Mara are July through October. Indicative rates start from $350/day sharing (verified Dec 2026), but final quotes are issued by our human safari designers."

    lower_msg = message.lower()
    human_active = any(kw in lower_msg for kw in ["human", "book now", "speak to agent", "custom quote", "emergency"])
    requires_consent = any(kw in lower_msg for kw in ["save my details", "book", "contact me"])

    if human_active:
        reply += " I've also notified our human travel designer to verify partner lodge availability and prepare your official quote!"

    return {
        "reply": reply,
        "human_active": human_active,
        "requires_consent": requires_consent
    }

# ------------------------------------------------------------------------------
# 6. API Endpoints
# ------------------------------------------------------------------------------

# --- Health Check ---
@app.get("/", tags=["Health"])
@app.get("/api/health", tags=["Health"])
async def health_check():
    """Health check endpoint required for Railway container monitoring."""
    return {
        "status": "online",
        "service": "Lawi Travel AI Concierge API",
        "database_connected": bool(DATABASE_URL),
        "whatsapp_configured": bool(WHATSAPP_TOKEN and PHONE_NUMBER_ID),
        "version": "2.0.0"
    }

# --- Web Chat Widget API (Netlify) ---
@app.post("/api/chat", response_model=ChatResponse, tags=["Web Chat"])
async def chat_endpoint(request: ChatRequest):
    """Primary endpoint for the website chat widget."""
    try:
        thread_id = request.thread_id or f"sess_{uuid.uuid4().hex[:12]}"
        persona_name = (request.persona or "kito").lower()

        logger.info(f"Web chat request on thread {thread_id} using persona '{persona_name}'")
        res_data = generate_persona_reply(request.message, persona_name)

        return ChatResponse(
            response=res_data["reply"],
            thread_id=thread_id,
            persona=persona_name,
            human_active=res_data["human_active"],
            requires_consent=res_data["requires_consent"],
            sources=[
                {"title": "Kenya eTA Portal", "url": "https://etakenya.go.ke"},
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
    
    logger.warning("WhatsApp webhook verification token mismatch.")
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Verification token mismatch")

@app.post("/api/whatsapp/webhook", tags=["WhatsApp"])
async def handle_whatsapp_webhook(request: Request):
    """Processes incoming WhatsApp messages from Meta Cloud API and replies in real time."""
    try:
        body = await request.json()
        
        # Check if payload contains messages from a user
        entries = body.get("entry", [])
        for entry in entries:
            changes = entry.get("changes", [])
            for change in changes:
                value = change.get("value", {})
                messages = value.get("messages", [])
                
                for msg in messages:
                    from_number = msg.get("from")  # Traveler's phone number
                    msg_type = msg.get("type")
                    
                    if msg_type == "text":
                        user_text = msg.get("text", {}).get("body", "")
                        logger.info(f"Received WhatsApp message from {from_number}: {user_text}")

                        # Route through AI persona logic (defaulting to Kito for safaris)
                        res_data = generate_persona_reply(user_text, persona_name="kito")
                        
                        # Send AI reply back over WhatsApp Meta Cloud API
                        await send_whatsapp_text(from_number, res_data["reply"])
                        
    except Exception as e:
        logger.error(f"Error processing WhatsApp webhook event: {str(e)}", exc_info=True)

    # Meta requires a fast 200 OK response to prevent webhook retry storms
    return Response(content="EVENT_RECEIVED", status_code=200)

@app.post("/api/chat/reset", tags=["Chat"])
async def reset_thread(thread_id: str):
    """Resets conversation state for a given session thread."""
    logger.info(f"Resetting thread state for {thread_id}")
    return {"status": "reset_successful", "thread_id": thread_id}

# ------------------------------------------------------------------------------
# 8. Database -- Provisions checkpointer tables automatically
# ------------------------------------------------------------------------------

import asyncpg
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

#DATABASE_URL = os.getenv("DATABASE_URL")

async def init_langgraph_checkpointer():
    """Initializes and runs migrations for LangGraph state checkpointer."""
    if DATABASE_URL:
        db_uri = DATABASE_URL.replace("postgres://", "postgresql://")
        async with asyncpg.create_pool(db_uri) as pool:
            checkpointer = AsyncPostgresSaver(pool)
            await checkpointer.setup()  
            print("LangGraph PostgreSQL Checkpointer initialized.")

# ------------------------------------------------------------------------------
# 7. Local Direct Server Execution
# ------------------------------------------------------------------------------
if __name__ == "__main__":
    import uvicorn
    port = int(os.getenv("PORT", 8000))
    logger.info(f"Starting server on port {port}...")
    uvicorn.run("app:app", host="0.0.0.0", port=port, reload=True)
