"""
backend/catalog.py
The ShopEase product list and checkout validation.
Prices are ALWAYS taken from this list on the server. The browser only says which
product and how many, so nobody can change a price by editing the page.
"""
import re

PRODUCTS = [
    {"id": "P01", "name": "Wireless Earbuds", "price": 49.99, "blurb": "Bluetooth 5, 20 h battery"},
    {"id": "P02", "name": "Cotton T-Shirt (M)", "price": 14.00, "blurb": "Soft everyday cotton"},
    {"id": "P03", "name": "Backpack", "price": 39.90, "blurb": "15-inch laptop sleeve"},
    {"id": "P04", "name": "Bluetooth Speaker", "price": 59.00, "blurb": "Water resistant, 12 h play"},
    {"id": "P05", "name": "Water Bottle", "price": 12.50, "blurb": "Steel, 750 ml"},
    {"id": "P06", "name": "Notebook Pack", "price": 4.20, "blurb": "Pack of 3, ruled"},
    {"id": "P07", "name": "Desk Lamp", "price": 24.00, "blurb": "LED, three brightness levels"},
    {"id": "P08", "name": "Running Shoes (42)", "price": 74.99, "blurb": "Light, breathable mesh"},
    {"id": "P09", "name": "Phone Case", "price": 9.50, "blurb": "Shock absorbing"},
]
_BY_ID = {p["id"]: p for p in PRODUCTS}
MAX_QTY, MAX_LINES = 10, 10
EMAIL_OK = re.compile(r"^[\w.+\-]+@[\w\-]+(?:\.[\w\-]+)+$")


def build_items(cart):
    """cart: [{'id': 'P01', 'qty': 2}] -> items for the order. Raises ValueError if invalid."""
    if not cart or len(cart) > MAX_LINES:
        raise ValueError("Your cart is empty or too large.")
    merged = {}
    for line in cart:
        product = _BY_ID.get(line.get("id"))
        if product is None:
            raise ValueError("Unknown product in the cart.")
        try:
            qty = int(line.get("qty", 1))
        except (TypeError, ValueError):
            raise ValueError("Invalid quantity.")
        if not 1 <= qty <= MAX_QTY:
            raise ValueError(f"Quantity must be between 1 and {MAX_QTY}.")
        merged[product["id"]] = merged.get(product["id"], 0) + qty
    if any(q > MAX_QTY for q in merged.values()):
        raise ValueError(f"You can order at most {MAX_QTY} of one product.")
    return [{"name": _BY_ID[pid]["name"], "qty": q, "price": _BY_ID[pid]["price"]}
            for pid, q in merged.items()]


def check_customer(name, email, city):
    name, email, city = (name or "").strip(), (email or "").strip(), (city or "").strip()
    if not name or len(name) > 80:
        raise ValueError("Please enter your name.")
    if not EMAIL_OK.match(email) or len(email) > 120:
        raise ValueError("Please enter a valid email address.")
    if not city or len(city) > 60:
        raise ValueError("Please enter your city.")
    return name, email, city
