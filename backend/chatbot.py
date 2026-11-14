"""
backend/chatbot.py
Conversation layer for the ShopEase FAQ bot.

Order of checks:
  1. handover request        -> simulated ticket
  2. goodbye / thanks / greeting (only when the WHOLE message is that)
  3. FAQ engine, with the last topic as context for short follow-ups
  4. order-number note, or "order noted" when only an order number was sent

Stateless: everything needed arrives in the request (history, last_topic).
"""
import random
import re

from backend.storage import append_log
from nlp.engine import FAQEngine
from nlp.preprocessing import clean_text, extract_entities, preprocess

# Loaded once when the server starts, reused for every request.
engine = FAQEngine()

HANDOVER_FAQ_ID = "FAQ033"                     # "Can I talk to a human agent?"
ORDER_CATEGORIES = {"Orders & Tracking", "Shipping", "Returns & Refunds"}
ORDER_SHORTCUTS = ["FAQ001", "FAQ002", "FAQ003", "FAQ012"]   # track, cancel, address, return

REPLIES = {
    "suggest": "I'm not completely sure I understood. Did you mean one of these?",
    "fallback": ("Sorry, I don't have an answer for that. You can rephrase your "
                 "question, or I can pass you to a human agent."),
    "empty": "Please type your question and I'll do my best to help.",
    "greeting": ("Hi! I'm the ShopEase assistant. I can help with orders, shipping, "
                 "returns, payments and your account. What would you like to know?"),
    "thanks": "You're welcome! Is there anything else I can help you with?",
    "goodbye": "Thanks for chatting with ShopEase. Have a great day!",
}

# ------------------------------------------------------------ rule-based intents
# A message counts only if EVERY word is in the intent's vocabulary and at least
# one word is a "core" word. That keeps "hello, I need help with returns" out.
GREETING_CORE = {"hi", "hii", "hiii", "hello", "hellooo", "hey", "heyy", "hiya",
                 "howdy", "yo", "greetings", "salam", "assalamualaikum", "assalam",
                 "alaikum", "morning", "afternoon", "evening"}
GREETING_FILLER = {"good", "there", "bot", "team", "everyone", "how", "are", "you",
                   "doing", "o", "dear", "sir", "madam"}

THANKS_CORE = {"thanks", "thank", "thx", "ty", "tysm", "appreciate", "appreciated",
               "ok", "okay", "alright", "cool", "great", "nice", "perfect",
               "awesome", "helpful"}
THANKS_FILLER = {"you", "so", "much", "very", "a", "lot", "for", "your", "the",
                 "help", "info", "that", "it", "this", "got", "was", "is",
                 "really", "all", "no", "nope", "bot"}

GOODBYE_CORE = {"bye", "goodbye", "cya", "ttyl", "exit", "quit", "later", "night", "soon"}
GOODBYE_FILLER = {"good", "see", "you", "take", "care", "talk", "have", "a", "nice",
                  "day", "thanks", "thank", "ok", "okay", "all", "that", "for",
                  "now", "bot", "everyone", "got", "it"}

HANDOVER_RE = re.compile(
    r"\b(?:human|real person|live agent|live person|representative)\b"
    r"|\b(?:talk|speak|chat|connect|transfer|escalate)\b.*\b(?:agent|person|someone|staff|operator)\b"
    r"|\b(?:need|want)\b.*\b(?:agent|operator)\b"
    r"|^(?:an |the )?agent(?: please| now)?$"
)


def detect_intent(message):
    """Return 'handover', 'goodbye', 'thanks', 'greeting' or None."""
    cleaned = clean_text(message)
    if not cleaned:
        return None
    if HANDOVER_RE.search(cleaned):
        return "handover"

    tokens = cleaned.split()
    words = set(tokens)
    if len(tokens) > 8:
        return None
    if words & GOODBYE_CORE and words <= GOODBYE_CORE | GOODBYE_FILLER:
        return "goodbye"
    if words & THANKS_CORE and words <= THANKS_CORE | THANKS_FILLER:
        return "thanks"
    smalltalk = {"how", "are", "you"} <= words
    if (words & GREETING_CORE or smalltalk) and words <= GREETING_CORE | GREETING_FILLER:
        return "greeting"
    return None


# ------------------------------------------------------------ context
FOLLOWUP_STARTS = ("what about", "how about", "and ", "what if", "also ", "then ")


def is_followup(message):
    """Short or 'what about...' messages are read against the last topic."""
    cleaned = clean_text(message)
    if not cleaned:
        return False
    return cleaned.startswith(FOLLOWUP_STARTS) or len(preprocess(message)) <= 2


# ------------------------------------------------------------ helpers
def _clean_history(history):
    """History comes from the browser, so keep only well-formed turns."""
    out = []
    for turn in (history or [])[-20:]:
        if (isinstance(turn, dict) and turn.get("role") in ("user", "bot")
                and isinstance(turn.get("text"), str)):
            out.append({"role": turn["role"], "text": turn["text"][:500]})
    return out


def _response(reply, status, topic, **extra):
    base = {
        "reply": reply, "status": status, "confidence": 0.0, "matched": None,
        "suggestions": [], "entities": {"order_ids": [], "emails": []},
        "topic": topic, "offer_handover": False, "ticket": None,
        "context_used": False,
    }
    base.update(extra)
    return base


def _build_ticket(history, entities):
    """Simulated ticket: id + the order number and last real question, if any."""
    order_id = entities["order_ids"][0] if entities["order_ids"] else None
    contact = entities["emails"][0] if entities["emails"] else None
    issue = None

    for turn in reversed(history):
        if turn["role"] != "user":
            continue
        if issue is None and clean_text(turn["text"]) and detect_intent(turn["text"]) is None:
            issue = turn["text"][:120]
        if order_id is None:
            found = extract_entities(turn["text"])["order_ids"]
            order_id = found[0] if found else None
        if issue and order_id:
            break

    return {"id": f"TKT-{random.randint(100000, 999999)}",
            "order_id": order_id, "contact": contact, "issue": issue,
            "simulated": True}


def _handover(history, entities, last_topic):
    ticket = _build_ticket(history, entities)
    append_log("tickets.jsonl", {"id": ticket["id"], "order_id": ticket["order_id"],
                                 "issue": ticket["issue"]})
    reply = (f"I've created ticket {ticket['id']} and passed this conversation to "
             "our support team. During support hours (Monday to Saturday, 9 AM to "
             "8 PM) they usually reply within a few minutes. This is a demo, so the "
             "handover is simulated and no real agent will contact you.")
    return _response(reply, "handover", last_topic, entities=entities, ticket=ticket)


# ------------------------------------------------------------ main entry
def get_reply(message, history=None, last_topic=None):
    """
    message    : the user's text
    history    : earlier turns [{role, text}], used for the handover ticket
    last_topic : FAQ id of the last answered question (context for follow-ups)
    """
    message = (message or "").strip()
    history = _clean_history(history)
    entities = extract_entities(message)

    intent = detect_intent(message)
    if intent == "handover":
        return _handover(history, entities, last_topic)
    if intent in ("greeting", "thanks", "goodbye"):
        topic = None if intent == "goodbye" else last_topic
        return _response(REPLIES[intent], intent, topic)

    use_context = bool(last_topic) and is_followup(message)
    result = engine.match(message, context_id=last_topic if use_context else None)
    status = result["status"]
    order_ids = entities["order_ids"]

    if status == "answer":
        matched = result["matched"]
        if matched["id"] == HANDOVER_FAQ_ID:          # "can I talk to a human agent?"
            return _handover(history, entities, last_topic)

        reply = result["answer"]
        if order_ids and matched["category"] in ORDER_CATEGORIES:
            reply = (f"Thanks for sharing order {order_ids[0]}. I can't look up live "
                     "order details in this demo, so here is how to handle it:\n\n" + reply)
        return _response(reply, "answer", matched["id"],
                         confidence=result["confidence"], matched=matched,
                         suggestions=result["suggestions"], entities=entities,
                         context_used=result["context_applied"])

    if status == "empty" and order_ids:               # only an order number was sent
        shortcuts = [engine.faqs[engine.index_of[i]] for i in ORDER_SHORTCUTS
                     if i in engine.index_of]
        reply = (f"Thanks, I've noted order {order_ids[0]}. I can't look up live order "
                 "details in this demo, but I can explain how to track, cancel, "
                 "change the address of, or return an order. What would you like to do?")
        return _response(reply, "order_noted", last_topic, entities=entities,
                         suggestions=[{"id": f["id"], "question": f["question"],
                                       "category": f["category"]} for f in shortcuts])

    return _response(REPLIES[status], status, last_topic,
                     confidence=result["confidence"],
                     suggestions=result["suggestions"], entities=entities,
                     offer_handover=(status == "fallback"),
                     context_used=result["context_applied"])