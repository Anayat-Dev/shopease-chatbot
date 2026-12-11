"""
backend/main.py
FastAPI app for the ShopEase chatbot (FAQ engine + live order lookups).
Run from the project root:  uvicorn backend.main:app --reload

Admin pages are OFF unless the ADMIN_KEY environment variable is set.
"""
import hmac
import os
import time
from collections import defaultdict, deque
from pathlib import Path
from typing import Literal, Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from backend import catalog, order_flow
from backend.chatbot import engine, get_reply
from backend.orders import STATUS_LABELS, get_store
from backend.storage import append_log

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"

app = FastAPI(
    title="ShopEase Chatbot",
    description="Retrieval-based FAQ bot (TF-IDF + cosine similarity) with live order "
                "lookups. Sample data only.",
    version="0.3.0",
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


class ItemIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    qty: int = Field(default=1, ge=1, le=99)
    price: float = Field(gt=0, le=100000)


class NewOrder(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    email: str = Field(min_length=3, max_length=120)
    city: str = Field(default="", max_length=60)
    items: list[ItemIn] = Field(min_length=1, max_length=20)


class CartLine(BaseModel):
    id: str = Field(max_length=10)
    qty: int = Field(default=1, ge=1, le=10)


class Checkout(BaseModel):
    name: str = Field(max_length=80)
    email: str = Field(max_length=120)
    city: str = Field(max_length=60)
    items: list[CartLine] = Field(min_length=1, max_length=10)


class StatusUpdate(BaseModel):
    status: str
    note: Optional[str] = Field(default=None, max_length=200)


# ------------------------------------------------------------ chatbot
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


# ------------------------------------------------------------ shop (customer side)
_checkouts = defaultdict(deque)          # client address -> times of recent orders
CHECKOUT_LIMIT, CHECKOUT_WINDOW = 10, 3600


@app.get("/api/products")
def products():
    return {"products": catalog.PRODUCTS, "currency": "USD"}


@app.post("/api/checkout")
def checkout(body: Checkout, request: Request):
    """Place an order from the shop page. Prices come from the server's own product list."""
    try:
        store = get_store()
    except Exception:
        raise HTTPException(status_code=503, detail="The order database is not reachable right now.")
    if not store.supports_admin:
        raise HTTPException(status_code=501, detail="Ordering is only available in the built-in shop.")
    who, now = request.client.host if request.client else "unknown", time.time()
    recent = _checkouts[who]
    while recent and now - recent[0] > CHECKOUT_WINDOW:
        recent.popleft()
    if len(recent) >= CHECKOUT_LIMIT:
        raise HTTPException(status_code=429, detail="Too many orders from this device. Try again later.")
    try:
        name, email, city = catalog.check_customer(body.name, body.email, body.city)
        items = catalog.build_items([line.model_dump() for line in body.items])
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err))
    order = store.create_order(name, email, items, city, auto=True)
    recent.append(now)
    return {"order_id": order["id"], "total": order["total"], "currency": order["currency"],
            "status": order["status"], "eta": order["eta"]}


# ------------------------------------------------------------ order API (customer side)
@app.get("/api/orders/{order_id}")
def get_order(order_id: str, email: str):
    """Same rule as the chatbot: order number AND matching email, otherwise a generic 404."""
    try:
        order = get_store().verify(order_id.upper(), email)
    except Exception:
        raise HTTPException(status_code=502, detail="Order system unavailable.")
    if order is None:
        raise HTTPException(status_code=404, detail="No order matches that number and email.")
    return order_flow.public_view(order)


# ------------------------------------------------------------ admin (shop owner side)
def require_admin(x_admin_key: Optional[str] = Header(default=None)):
    expected = os.environ.get("ADMIN_KEY")
    if not expected:
        raise HTTPException(status_code=503,
                            detail="Admin is disabled. Set the ADMIN_KEY environment variable.")
    if not x_admin_key or not hmac.compare_digest(x_admin_key.encode(), expected.encode()):
        raise HTTPException(status_code=401, detail="Wrong admin key.")


def _need_admin_store():
    store = get_store()
    if not store.supports_admin:
        raise HTTPException(status_code=501,
                            detail="The connected shop is managed in its own dashboard.")
    return store


@app.get("/api/admin/orders", dependencies=[Depends(require_admin)])
def admin_list():
    return {"orders": _need_admin_store().list_orders(),
            "statuses": list(STATUS_LABELS)}


@app.post("/api/admin/orders", dependencies=[Depends(require_admin)])
def admin_create(body: NewOrder):
    return _need_admin_store().create_order(
        body.name, body.email, [i.model_dump() for i in body.items], body.city)


@app.post("/api/admin/reset", dependencies=[Depends(require_admin)])
def admin_reset():
    """Delete all orders and restore the sample ones, to repeat the demo."""
    _need_admin_store().reset_demo()
    return {"reset": True}


@app.post("/api/admin/orders/{order_id}/status", dependencies=[Depends(require_admin)])
def admin_status(order_id: str, body: StatusUpdate):
    if body.status not in STATUS_LABELS:
        raise HTTPException(status_code=400, detail="Unknown status.")
    order = _need_admin_store().update_status(order_id.upper(), body.status, body.note)
    if order is None:
        raise HTTPException(status_code=404, detail="Order not found.")
    return order


# ---- frontend (same app, same port) ----
app.mount("/static", StaticFiles(directory=FRONTEND_DIR), name="static")


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(FRONTEND_DIR / "index.html")


@app.get("/shop", include_in_schema=False)
def shop_page():
    return FileResponse(FRONTEND_DIR / "shop.html")


@app.get("/admin", include_in_schema=False)
def admin_page():
    return FileResponse(FRONTEND_DIR / "admin.html")
