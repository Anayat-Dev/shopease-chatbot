"""
backend/main.py
FastAPI app for the ShopEase FAQ chatbot.
Run from the project root:  uvicorn backend.main:app --reload
"""
from pathlib import Path
from typing import Literal, Optional

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from backend.chatbot import engine, get_reply
from backend.storage import append_log

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"

app = FastAPI(
    title="ShopEase FAQ Chatbot",
    description="Retrieval-based FAQ bot (TF-IDF + cosine similarity). "
                "Sample data only.",
    version="0.2.0",
)


class ChatRequest(BaseModel):
    message: str = Field(default="", max_length=500)
    history: list[dict] = Field(default_factory=list, max_length=40)
    last_topic: Optional[str] = Field(default=None, max_length=20)


class FeedbackRequest(BaseModel):
    rating: Literal["up", "down"]
    message: str = Field(default="", max_length=500)
    reply: str = Field(default="", max_length=2000)
    faq_id: Optional[str] = Field(default=None, max_length=20)
    confidence: Optional[float] = None


@app.get("/api/health")
def health():
    return {"status": "ok", "faqs": len(engine.faqs)}


@app.get("/api/categories")
def categories():
    """Category -> questions, for the UI's shortcut buttons."""
    grouped = {}
    for faq in engine.faqs:
        grouped.setdefault(faq["category"], []).append(
            {"id": faq["id"], "question": faq["question"]})
    return grouped


@app.post("/api/chat")
def chat(req: ChatRequest):
    return get_reply(req.message, req.history, req.last_topic)


@app.post("/api/feedback")
def feedback(req: FeedbackRequest):
    """Record a thumbs up/down. 'saved' is False if the log folder isn't writable."""
    return {"saved": append_log("feedback.jsonl", req.model_dump())}


# ---- frontend (same app, same port) ----
app.mount("/static", StaticFiles(directory=FRONTEND_DIR), name="static")


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(FRONTEND_DIR / "index.html")