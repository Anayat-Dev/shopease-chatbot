"""
backend/orders/adapters.py
Connects the chatbot to a REAL online shop. The chatbot code does not change: it
only needs an object with get / verify / cancel (see OrderStore in store.py).

WooCommerce is included as the worked example (its REST API is simple and stable).
A Shopify adapter follows the same pattern: fetch the order, map its fields into the
dictionary returned by _to_order() below.

NOTE: written from WooCommerce's public REST API (wc/v3) and not tested against a live
store. Test it with a free test shop before you rely on it.
"""
import base64
import json
import os
import urllib.error
import urllib.request

from backend.orders.store import CURRENCY, OrderStore

# WooCommerce status -> ShopEase status
_WOO_STATUS = {
    "pending": "processing", "on-hold": "processing", "processing": "processing",
    "completed": "delivered", "cancelled": "cancelled", "refunded": "cancelled",
    "failed": "cancelled",
}


class WooCommerceStore(OrderStore):
    """Reads orders from a WooCommerce shop.
    Environment variables: WC_URL (https://myshop.com), WC_KEY, WC_SECRET."""

    def __init__(self, base_url=None, key=None, secret=None, timeout=8):
        self.base = (base_url or os.environ["WC_URL"]).rstrip("/")
        self.key = key or os.environ["WC_KEY"]
        self.secret = secret or os.environ["WC_SECRET"]
        self.timeout = timeout

    def _request(self, path, method="GET", body=None):
        token = base64.b64encode(f"{self.key}:{self.secret}".encode()).decode()
        req = urllib.request.Request(
            f"{self.base}/wp-json/wc/v3/{path}", method=method,
            data=json.dumps(body).encode() if body is not None else None,
            headers={"Authorization": f"Basic {token}", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return json.loads(resp.read().decode())
        except urllib.error.HTTPError as err:
            if err.code == 404:
                return None
            raise

    @staticmethod
    def _number(order_id):
        digits = "".join(ch for ch in str(order_id) if ch.isdigit())
        return digits or None

    @staticmethod
    def _to_order(w):
        billing, shipping = w.get("billing") or {}, w.get("shipping") or {}
        status = _WOO_STATUS.get(w.get("status"), "processing")
        return {
            "id": f"SE-{w['id']}",
            "name": (billing.get("first_name", "") + " " + billing.get("last_name", "")).strip()
                    or "Customer",
            "email": billing.get("email", ""), "status": status,
            "placed_at": w.get("date_created_gmt", "") + "+00:00",
            "city": shipping.get("city") or billing.get("city"),
            "carrier": None, "tracking_number": None, "eta": None,
            "total": float(w.get("total") or 0), "currency": w.get("currency") or CURRENCY,
            "items": [{"name": i["name"], "qty": i["quantity"],
                       "price": float(i["price"] or 0)} for i in w.get("line_items", [])],
            "events": [{"ts": w.get("date_created_gmt", "") + "+00:00",
                        "status": "processing", "note": "Order placed"}],
        }

    def get(self, order_id):
        number = self._number(order_id)
        data = self._request(f"orders/{number}") if number else None
        return self._to_order(data) if data and "id" in data else None

    def cancel(self, order_id):
        order = self.get(order_id)
        if not order:
            return False, "not_found"
        if order["status"] != "processing":
            return False, order["status"]
        self._request(f"orders/{self._number(order_id)}", "PUT", {"status": "cancelled"})
        order["status"] = "cancelled"
        return True, order
