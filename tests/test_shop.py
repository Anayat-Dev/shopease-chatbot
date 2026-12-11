"""
Run from the project root:  python tests/test_shop.py
Checks the product list, checkout validation and the automatic order progress.
"""
import os
import sys
import tempfile
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["ORDERS_DB"] = str(Path(tempfile.mkdtemp()) / "shop_test.db")
os.environ["DEMO_STAGE_MINUTES"] = "3"

from backend import catalog, order_flow                      # noqa: E402
from backend.orders import SqliteOrderStore, store as store_module   # noqa: E402

passed = failed = 0


def check(name, condition):
    global passed, failed
    passed, failed = (passed + 1, failed) if condition else (passed, failed + 1)
    print("  ok   " if condition else "  FAIL ", name)


def raises(fn, *a):
    try:
        fn(*a)
    except ValueError:
        return True
    return False


print("catalog and checkout validation")
items = catalog.build_items([{"id": "P01", "qty": 2}, {"id": "P01", "qty": 1}, {"id": "P06", "qty": 3}])
check("same product is merged", items[0] == {"name": "Wireless Earbuds", "qty": 3, "price": 49.99})
check("price comes from the server list", items[1]["price"] == 4.20)
check("unknown product rejected", raises(catalog.build_items, [{"id": "P99", "qty": 1}]))
check("quantity over 10 rejected", raises(catalog.build_items, [{"id": "P01", "qty": 11}]))
check("empty cart rejected", raises(catalog.build_items, []))
check("bad email rejected", raises(catalog.check_customer, "Ali", "not-an-email", "Lahore"))
check("missing city rejected", raises(catalog.check_customer, "Ali", "ali@example.com", ""))
check("good customer accepted", catalog.check_customer(" Ali ", "ali@example.com", "Lahore") == ("Ali", "ali@example.com", "Lahore"))

print("automatic order progress (time is simulated)")
store = SqliteOrderStore()
order = store.create_order("Ali Raza", "ali@example.com", items, "Lahore", auto=True)
oid = order["id"]
check("new shop order starts as processing", order["status"] == "processing" and order["auto"])
base = store_module._now()


def at(minutes):
    store_module._now = lambda: base + timedelta(minutes=minutes)


at(1);  check("1 min: still processing", store.get(oid)["status"] == "processing")
at(4);  check("4 min: packed", store.get(oid)["status"] == "packed")
at(7);  o = store.get(oid)
check("7 min: shipped with carrier and tracking number", o["status"] == "shipped" and o["carrier"] and o["tracking_number"])
check("shipped order has a delivery estimate", bool(o["eta"]))
at(10); check("10 min: out for delivery", store.get(oid)["status"] == "out_for_delivery")
at(13); o = store.get(oid)
check("13 min: delivered, no more estimate", o["status"] == "delivered" and o["eta"] is None)
check("timeline has all five steps", [e["status"] for e in o["events"]] ==
      ["processing", "packed", "shipped", "out_for_delivery", "delivered"])

print("cancel window")
store_module._now = lambda: base
o2 = store.create_order("Sana", "sana@example.com", items, "Multan", auto=True)
at(1);  check("cancel works in the first stage", store.cancel(o2["id"])[0])
o3 = store.create_order("Noor", "noor@example.com", items, "Quetta", auto=True)
store_module._now = lambda: base + timedelta(minutes=10)
ok, why = store.cancel(o3["id"])
check("cancel refused once packed", not ok and why != "not_found")

print("admin override and sample orders")
o4 = store.create_order("Adil", "adil@example.com", items, "Sukkur", auto=True)
store.update_status(o4["id"], "packed", "Set by admin")
store_module._now = lambda: base + timedelta(minutes=60)
check("manual change stops automatic progress", store.get(o4["id"])["status"] == "packed")
check("sample orders are never auto-advanced", store.get("SE-100102")["status"] == "packed")

print("chatbot lookup sees the shop order")
store_module._now = lambda: base + timedelta(minutes=13)
r = order_flow.handle(f"track {oid} ali@example.com", [], store)
check("tracking a shop order works", r["status"] == "order" and r["order"]["status"] == "delivered")

print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
