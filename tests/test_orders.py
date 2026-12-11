"""
Run from the project root:  python tests/test_orders.py
Checks the order database and the order-lookup flow (no web server needed).
"""
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["ORDERS_DB"] = str(Path(tempfile.mkdtemp()) / "test_orders.db")   # throwaway database

from backend import order_flow                       # noqa: E402
from backend.orders import SqliteOrderStore          # noqa: E402

store = SqliteOrderStore()
passed = failed = 0


def check(name, condition):
    global passed, failed
    if condition:
        passed += 1
        print("  ok   ", name)
    else:
        failed += 1
        print("  FAIL ", name)


def ask(message, history=None):
    return order_flow.handle(message, history or [], store)


print("entity extraction")
check("SE-123456", order_flow.find_order_id("track SE-123456") == "SE-123456")
check("lowercase se123456", order_flow.find_order_id("where is se123456?") == "SE-123456")
check("#123456", order_flow.find_order_id("status of #123456") == "SE-123456")
check("bare 6 digits with a track word", order_flow.find_order_id("track order 123456") == "SE-123456")
check("bare 6 digits alone", order_flow.find_order_id("123456") == "SE-123456")
check("digits inside an email are ignored", order_flow.find_order_id("mail me at ali123456@example.com") is None)
check("no id in a normal question", order_flow.find_order_id("how do I track my order") is None)
check("email", order_flow.find_email("it is Demo@Example.com ok") == "Demo@Example.com")

print("verification")
r = ask("track SE-123456")
check("asks for email when none given", r["status"] == "order_verify" and r["order"] is None)
r = ask("track SE-123456 wrong@example.com")
check("wrong email -> generic refusal", r["status"] == "order_not_verified" and r["order"] is None)
r = ask("track SE-999999 demo@example.com")
check("unknown order -> same refusal (no leak)", r["status"] == "order_not_verified")
r = ask("track SE-123456 demo@example.com")
check("right email -> order card", r["status"] == "order" and r["order"]["id"] == "SE-123456")
check("card hides the email", "email" not in r["order"] and "name" not in r["order"])
check("email is case-insensitive", ask("track SE-123456 DEMO@EXAMPLE.COM")["status"] == "order")

print("two-step conversation (history carries the state)")
hist = [{"role": "user", "text": "track order 123456"},
        {"role": "bot", "text": "please type the email"}]
r = ask("demo@example.com", hist)
check("email typed alone completes the lookup", r["status"] == "order" and r["order"]["id"] == "SE-123456")
check("email alone with no order in history is ignored", ask("demo@example.com", []) is None)

print("statuses")
for oid, mail, status in [("SE-100101", "ayesha.khan@example.com", "processing"),
                          ("SE-100102", "bilal.ahmed@example.com", "packed"),
                          ("SE-123456", "demo@example.com", "shipped"),
                          ("SE-100103", "sara.malik@example.com", "out_for_delivery"),
                          ("SE-100104", "hamza.ali@example.com", "delivered"),
                          ("SE-100105", "fatima.noor@example.com", "cancelled")]:
    r = ask(f"where is {oid} {mail}")
    check(f"{oid} is {status}", r["order"]["status"] == status)
r = ask("track SE-123456 demo@example.com")
check("shipped reply shows carrier and tracking number",
      "ShopEase Express" in r["reply"] and "SEX90017234" in r["reply"])

print("cancellation")
r = ask("cancel order SE-100101 ayesha.khan@example.com")
check("cancel asks for confirmation first", r["status"] == "order_cancel_ask" and r["suggestions"])
check("order is still processing after the question", store.get("SE-100101")["status"] == "processing")
hist = [{"role": "user", "text": "cancel order SE-100101 ayesha.khan@example.com"}]
r = ask("Confirm cancel SE-100101", hist)
check("confirm cancels it (email taken from history)", r["status"] == "order_cancelled")
check("database now says cancelled", store.get("SE-100101")["status"] == "cancelled")
r = ask("cancel order SE-123456 demo@example.com")
check("shipped order cannot be cancelled", r["status"] == "order" and "can't be cancelled" in r["reply"])
r = ask("Confirm cancel SE-123456 demo@example.com")
check("confirm does not cancel a shipped order", store.get("SE-123456")["status"] == "shipped")
check("confirm without the right email does nothing",
      ask("Confirm cancel SE-100102 wrong@example.com")["status"] == "order_not_verified"
      and store.get("SE-100102")["status"] == "packed")

print("policy questions are left to the FAQ engine")
check("return question", ask("can I return order SE-100104?") is None)
check("tracking question is not skipped", ask("where is my refund order SE-123456 demo@example.com") is not None)

print("admin updates are visible to the chatbot (real time)")
store.update_status("SE-123456", "delivered", "Delivered to customer")
r = ask("track SE-123456 demo@example.com")
check("status changed to delivered", r["order"]["status"] == "delivered")
created = store.create_order("Test User", "test.user@example.com",
                             [{"name": "Mug", "qty": 2, "price": 5.5}], "Quetta")
check("new order gets the next id", created["id"].startswith("SE-1") and created["total"] == 11.0)
check("new order can be tracked", ask(f"track {created['id']} test.user@example.com")["order"]["status"] == "processing")

print("brute force protection")
for _ in range(5):
    ask("track SE-100106 guess@example.com")
r = ask("track SE-100106 usman.tariq@example.com")
check("locked after 5 failures", r["status"] == "order_locked")

print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
