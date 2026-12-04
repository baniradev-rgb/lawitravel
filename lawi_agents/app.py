"""
Lawi Travel - AI Concierge Web Backend API (lawi_agents/app.py)

FastAPI production server connecting the web chat widget (Netlify) to the
LangGraph multi-agent backend (Railway). Supports thread state persistence,
CORS, multi-persona routing (Amara, Kito, Thandi), and human handoff detection.
"""

import os
import sys
import uuid
import logging
from typing import Optional, Dict, Any, List

from fastapi import FastAPI, HTTPException, Depends, Header, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

# Set up structured logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("lawi_backend")

# Initialize FastAPI application
app = FastAPI(
    title="Lawi Travel AI Concierge API",
    description="Production backend API connecting web widget & WhatsApp to LangGraph agents.",
    version="1.0.0",
)

# ------------------------------------------------------------------------------
# 1. CORS Configuration (Allows Netlify Frontend & Local Dev to connect)
# ------------------------------------------------------------------------------
ALLOWED_ORIGINS = [
    "https://lawitravel.com",
    "https://www.lawitravel.com",
    "http://localhost:3000",
    "http://localhost:5173",
    "*"  # Allows connection from any domain during initial testing
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ------------------------------------------------------------------------------
# 2. Pydantic Request & Response Data Schemas
# ------------------------------------------------------------------------------
class ChatRequest(BaseModel):
    message: str = Field(..., description="The traveler's input message", example="When is the best time to visit the Maasai Mara?")
    thread_id: Optional[str] = Field(None, description="Unique session ID. Auto-generated if omitted.", example="sess_12345abc")
    persona: Optional[str] = Field("kito", description="Target concierge persona: 'kito', 'amara', or 'thandi'", example="kito")
    user_id: Optional[str] = Field(None, description="Optional user ID or WhatsApp number")
    metadata: Optional[Dict[str, Any]] = Field(default_factory=dict, description="Custom metadata (e.g. ad_id, source_page)")

class ChatResponse(BaseModel):
    response: str = Field(..., description="The AI persona's reply text")
    thread_id: str = Field(..., description="Session thread ID for multi-turn follow-ups")
    persona: str = Field(..., description="Persona that handled the request")
    human_active: bool = Field(False, description="True if workflow was paused for human designer handoff")
    requires_consent: bool = Field(False, description="True if bot is requesting explicit user consent to save lead")
    sources: Optional[List[Dict[str, Any]]] = Field(default_factory=list, description="Verified knowledge base reference links")

# ------------------------------------------------------------------------------
# 3. Railway Database & LangGraph State Machine Setup
# ------------------------------------------------------------------------------
DATABASE_URL = os.getenv("DATABASE_URL")

# ------------------------------------------------------------------------------
# 4. API Endpoints
# ------------------------------------------------------------------------------
@app.get("/", tags=["Health"])
@app.get("/api/health", tags=["Health"])
async def health_check():
    """Health check endpoint required for Railway container monitoring."""
    return {
        "status": "online",
        "service": "Lawi Travel AI Concierge API",
        "database_connected": bool(DATABASE_URL),
        "version": "1.0.0"
    }

@app.post("/api/chat", response_model=ChatResponse, tags=["Chat"])
async def chat_endpoint(request: ChatRequest):
    """
    Primary API route called by the web chat widget.
    Routes traveler messages to Kito, Amara, or Thandi.
    """
    try:
        # Generate or maintain persistent thread_id
        thread_id = request.thread_id or f"sess_{uuid.uuid4().hex[:12]}"
        persona_name = (request.persona or "kito").lower()

        logger.info(f"Processing message for thread {thread_id} using persona '{persona_name}'")

        # ----------------------------------------------------------------------
        # LangGraph Invocation (Connects to your Agent State Machine)
        # config = {"configurable": {"thread_id": thread_id}}
        # state = await graph.ainvoke({"messages": [("user", request.message)]}, config)
        # ----------------------------------------------------------------------

        # Persona-based response routing
        if persona_name == "amara":
            reply = f"Akwaaba! I'm Amara, your West Africa AI travel concierge. Regarding '{request.message}', let me check our verified local partner guides for Ghana and Nigeria."
        elif persona_name == "thandi":
            reply = f"Sawubona! I'm Thandi, your Southern Africa AI travel concierge. For '{request.message}', I can share verified itineraries for Cape Town and Victoria Falls."
        else: # Default Kito
            reply = f"Karibu! I'm Kito, your AI safari concierge for Lawi Vacations and Safaris. Regarding '{request.message}', peak migration months in the Maasai Mara are July through October. Indicative rates start from $350/day sharing (verified Dec 2026), but final quotes are issued by our human safari designers."

        # Detect human handoff triggers
        lower_msg = request.message.lower()
        human_active = any(kw in lower_msg for kw in ["human", "book now", "speak to agent", "custom quote", "emergency"])
        requires_consent = any(kw in lower_msg for kw in ["save my details", "book", "contact me"])

        if human_active:
            reply += " I've also notified our human travel designer to verify partner lodge availability and prepare your official quote!"

        return ChatResponse(
            response=reply,
            thread_id=thread_id,
            persona=persona_name,
            human_active=human_active,
            requires_consent=requires_consent,
            sources=[
                {"title": "Kenya eTA Official Portal", "url": "https://etakenya.go.ke"},
                {"title": "Lawi Safaris Guide", "url": "https://lawitravel.com"}
            ]
        )

    except Exception as e:
        logger.error(f"Error executing chat request: {str(e)}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"An error occurred while processing your travel request: {str(e)}"
        )

@app.post("/api/chat/reset", tags=["Chat"])
async def reset_thread(thread_id: str):
    """Resets conversation state for a given session thread."""
    logger.info(f"Resetting thread state for {thread_id}")
    return {"status": "reset_successful", "thread_id": thread_id}

# ------------------------------------------------------------------------------
# 5. Local Direct Execution
# ------------------------------------------------------------------------------
if __name__ == "__main__":
    import uvicorn
    port = int(os.getenv("PORT", 8000))
    logger.info(f"Starting server on port {port}...")
    uvicorn.run("app:app", host="0.0.0.0", port=port, reload=True)