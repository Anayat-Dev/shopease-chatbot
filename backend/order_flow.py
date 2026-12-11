"""
backend/order_flow.py
Live order lookups for the chatbot ("track order SE-123456").

NLP used here:
  * entity extraction  - order number and email address are pulled out with regular expressions
  * intent detection   - track / cancel / confirm-cancel, decided from keywords in the message
  * dialogue state     - read from the chat history the browser sends (the server stays stateless)

Privacy rule: details are shown only when the order number AND the email address on the
order both match. Every failure gets the same generic message, so nobody can use the bot
to find out which order numbers exist.
"""
import re
import time
from collections import defaultdict, deque

from backend.orders import CANCELLABLE, STATUS_LABELS

ID_RE = re.compile(r"\bse-?(\d{4,10})\b|#(\d{4,10})\b", re.IGNORECASE)
BARE_ID_RE = re.compile(r"(?<![\w@.\-])(\d{6})(?![\w@.\-])")
EMAIL_RE = re.compile(r"[\w.+\-]+@[\w\-]+(?:\.[\w\-]+)+")
ORDER_WORDS_RE = re.compile(
    r"\b(track\w*|status|where|arriv\w*|deliver\w*|ship\w*|parcel|package|order|details?|eta|"
    r"check|update)\b", re.IGNORECASE)
CANCEL_RE = re.compile(r"\bcancel\w*", re.IGNORECASE)
CONFIRM_RE = re.compile(r"\bconfirm\w*", re.IGNORECASE)
# Questions about policy for an order ("can I return order SE-1?") belong to the FAQ engine.
POLICY_RE = re.compile(r"\b(return\w*|refund\w*|exchange\w*|warranty|invoice|change (?:the |my )?address)\b",
                       re.IGNORECASE)

MAX_FAILURES, WINDOW_SECONDS = 5, 600
_failures = defaultdict(deque)           # order id -> times of failed verifications


# ------------------------------------------------------------ entity extraction
def find_email(text):
    match = EMAIL_RE.search(text or "")
    return match.group(0) if match else None


def find_order_id(text):
    """Return a normalised id like 'SE-123456', or None."""
    text = EMAIL_RE.sub(" ", text or "")
    match = ID_RE.search(text)
    if match:
        return "SE-" + (match.group(1) or match.group(2))
    bare = BARE_ID_RE.search(text)
    if bare and (ORDER_WORDS_RE.search(text) or text.strip() == bare.group(1)):
        return "SE-" + bare.group(1)
    return None


def _from_history(history, finder, limit=10):
    for turn in reversed(history[-limit:]):
        if turn["role"] == "user":
            found = finder(turn["text"])
            if found:
                return found
    return None


# ------------------------------------------------------------ rate limit
def _recent_failures(order_id):
    now, q = time.time(), _failures[order_id]
    while q and now - q[0] > WINDOW_SECONDS:
        q.popleft()
    return len(q)


# ------------------------------------------------------------ formatting
def _day(value):
    """'2026-12-07' or an ISO timestamp -> '07 Dec 2026'."""
    from datetime import datetime
    try:
        return f"{datetime.fromisoformat(value.replace('Z', '+00:00')):%d %b %Y}"
    except (ValueError, AttributeError):
        return value or ""


def public_view(order):
    """What the browser may see. Email, full name and street address never leave the server."""
    return {
        "id": order["id"], "status": order["status"],
        "status_label": STATUS_LABELS.get(order["status"], order["status"]),
        "placed_at": order["placed_at"], "items": order["items"], "total": order["total"],
        "currency": order["currency"], "carrier": order["carrier"],
        "tracking_number": order["tracking_number"], "eta": order["eta"], "city": order["city"],
        "can_cancel": order["status"] in CANCELLABLE,
        "events": [{"ts": e["ts"], "status": e["status"], "note": e["note"]}
                   for e in order["events"]],
    }


def _status_sentence(o):
    s = o["status"]
    if s == "processing":
        return "has been received and is being prepared. It has not been packed yet."
    if s == "packed":
        return "is packed and waiting for the courier to pick it up."
    if s == "shipped":
        carrier = f" with {o['carrier']}" if o["carrier"] else ""
        track = f" (tracking number {o['tracking_number']})" if o["tracking_number"] else ""
        eta = f" Expected delivery: {_day(o['eta'])}." if o["eta"] else ""
        return f"is on its way{carrier}{track}.{eta}"
    if s == "out_for_delivery":
        return "is out for delivery and should arrive today."
    if s == "delivered":
        last = o["events"][-1]["ts"] if o["events"] else ""
        return f"was delivered on {_day(last)}." if last else "was delivered."
    if s == "cancelled":
        return "has been cancelled."
    return f"is {STATUS_LABELS.get(s, s).lower()}."


def _card(reply, order, status="order", suggestions=None):
    return {"reply": reply, "status": status, "order": public_view(order),
            "suggestions": suggestions or []}


def _after_chips(order):
    if order["status"] == "delivered":
        return [{"id": "ORDER", "question": "How do I return an item?", "category": "Orders"}]
    if order["status"] in CANCELLABLE:
        return [{"id": "ORDER", "question": f"Cancel order {order['id']}", "category": "Orders"}]
    return []


# ------------------------------------------------------------ main entry
def handle(message, history, store):
    """Return a partial response dict for an order request, or None if this is not one.
    `store` is an order store, or a function that returns one (opened only when needed, so a
    database problem never breaks ordinary FAQ answers)."""
    get_store = store if callable(store) else (lambda: store)
    text = message or ""
    order_id, email = find_order_id(text), find_email(text)

    # "my email is ..." typed after the bot asked for it: the order number is in the history.
    if not order_id and email:
        order_id = _from_history(history, find_order_id)
    if not order_id:
        return None

    wants_cancel = bool(CANCEL_RE.search(text))
    if (POLICY_RE.search(text) and not wants_cancel
            and not re.search(r"\b(track\w*|status|where|arriv\w*|deliver\w*)\b", text, re.I)):
        return None                                  # policy question: let the FAQ engine answer

    email = email or _from_history(history, find_email)
    if not email:
        return {"reply": (f"I can look up order {order_id} for you. To protect your privacy, "
                          "please type the email address used for the order."),
                "status": "order_verify", "order": None, "suggestions": [], "order_id": order_id}

    if _recent_failures(order_id) >= MAX_FAILURES:
        return {"reply": ("Too many unsuccessful attempts for this order. Please wait a few "
                          "minutes, or ask for a human agent."),
                "status": "order_locked", "order": None, "suggestions": [], "order_id": order_id}

    try:
        store = get_store()
        order = store.verify(order_id, email)
    except Exception:                                # shop unreachable, bad credentials, ...
        return {"reply": ("Sorry, I can't reach the order system right now. Please try again in "
                          "a moment, or ask for a human agent."),
                "status": "order_error", "order": None, "suggestions": [], "order_id": order_id}

    if order is None:
        _failures[order_id].append(time.time())
        return {"reply": ("I couldn't match that order number with that email address. Please "
                          "check both and try again."),
                "status": "order_not_verified", "order": None, "suggestions": [],
                "order_id": order_id}

    first = (order["name"].split() or ["there"])[0]

    if wants_cancel:
        if CONFIRM_RE.search(text):                   # second step: actually cancel
            ok, result = store.cancel(order["id"])
            if ok:
                return {**_card(f"Done, {first}. Order {order['id']} has been cancelled. "
                                "If you already paid, the refund goes back to your original "
                                "payment method.", result, "order_cancelled"),
                        "order_id": order_id}
            order = store.get(order["id"]) or order   # fall through to the explanation below
        if order["status"] in CANCELLABLE:
            return {**_card(f"Order {order['id']} hasn't been packed yet, so it can still be "
                            "cancelled. Do you want me to cancel it?", order, "order_cancel_ask",
                            [{"id": "ORDER", "question": f"Confirm cancel {order['id']}",
                              "category": "Orders"}]),
                    "order_id": order_id}
        reasons = {
            "cancelled": "is already cancelled.",
            "delivered": "has already been delivered, so it can't be cancelled. You can return "
                         "it instead.",
        }
        why = reasons.get(order["status"],
                          "has already been packed or shipped, so it can't be cancelled "
                          "any more. You can refuse the delivery or return it once it arrives.")
        return {**_card(f"Order {order['id']} {why}", order, "order", _after_chips(order)),
                "order_id": order_id}

    return {**_card(f"Thanks, {first}. Order {order['id']} {_status_sentence(order)}",
                    order, "order", _after_chips(order)), "order_id": order_id}
