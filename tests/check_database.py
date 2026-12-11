"""
Checks the database the app will really use.
  Local SQLite:        python tests/check_database.py
  Online PostgreSQL:   set DATABASE_URL first (PowerShell: $env:DATABASE_URL="postgres://...")
                       then:  python tests/check_database.py
It creates one test order, tracks it, cancels it and reports. It does not delete anything.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend import order_flow                  # noqa: E402
from backend.orders import get_store            # noqa: E402

store = get_store()
print("Database:", "PostgreSQL (online)" if getattr(store, "pg", False) else "SQLite file")
steps = []


def step(name, ok):
    steps.append(ok)
    print("  ok   " if ok else "  FAIL ", name)


order = store.create_order("Check Script", "check.script@example.com",
                           [{"name": "Test item", "qty": 1, "price": 1.0}], "Testville")
step(f"created order {order['id']}", order["status"] == "processing")
step("order is found again", store.get(order["id"]) is not None)
reply = order_flow.handle(f"track {order['id']} check.script@example.com", [], store)
step("chatbot can track it", reply is not None and reply["status"] == "order")
step("wrong email is refused", order_flow.handle(f"track {order['id']} nobody@example.com", [], store)["status"] == "order_not_verified")
ok, _ = store.cancel(order["id"])
step("order can be cancelled", ok and store.get(order["id"])["status"] == "cancelled")
step("sample order SE-123456 exists", store.get("SE-123456") is not None)
print("\nALL GOOD" if all(steps) else "\nSOMETHING FAILED, send me this output")
sys.exit(0 if all(steps) else 1)
