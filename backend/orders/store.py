"""
backend/orders/store.py
The ShopEase order system: a small database of orders (SQLite locally, PostgreSQL online).

The chatbot never touches the database directly. It talks to an "order store"
with five methods (get, verify, cancel, update_status, list_orders), so the same
chatbot can run against this database, or against a real shop through
backend/orders/adapters.py.
"""
import hashlib
import json
import os
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

CURRENCY = "USD"

STATUS_LABELS = {
    "processing": "Processing",
    "packed": "Packed",
    "shipped": "Shipped",
    "out_for_delivery": "Out for delivery",
    "delivered": "Delivered",
    "cancelled": "Cancelled",
}
CANCELLABLE = {"processing"}          # an order can be cancelled until it is packed

_SCHEMA = """
CREATE TABLE IF NOT EXISTS orders (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    email       TEXT NOT NULL,
    status      TEXT NOT NULL,
    placed_at   TEXT NOT NULL,
    city        TEXT,
    carrier     TEXT,
    tracking    TEXT,
    eta         TEXT,
    total       DOUBLE PRECISION NOT NULL,
    items_json  TEXT NOT NULL,
    events_json TEXT NOT NULL,
    auto        INTEGER NOT NULL DEFAULT 0
)
"""

# Orders placed in the shop move through these stages by themselves as time passes.
STAGES = ["processing", "packed", "shipped", "out_for_delivery", "delivered"]
STAGE_NOTES = {"packed": "Packed at our warehouse", "shipped": "Handed to ShopEase Express",
               "out_for_delivery": "Out for delivery", "delivered": "Delivered"}


def stage_minutes():
    """Minutes each stage lasts for shop orders (DEMO_STAGE_MINUTES, default 3)."""
    try:
        return max(0.05, float(os.environ.get("DEMO_STAGE_MINUTES", "3")))
    except ValueError:
        return 3.0


def _now():
    return datetime.now(timezone.utc)


def _iso(dt):
    return dt.isoformat(timespec="seconds")


class OrderStore:
    """Interface every order source must follow (SQLite, WooCommerce, ...)."""
    supports_admin = False

    def get(self, order_id):                       # -> dict | None
        raise NotImplementedError

    def verify(self, order_id, email):             # -> dict | None (None = no match)
        order = self.get(order_id)
        if order and order["email"].strip().casefold() == (email or "").strip().casefold():
            return order
        return None

    def cancel(self, order_id):                    # -> (True, order) | (False, reason)
        raise NotImplementedError

    def update_status(self, order_id, status, note=None):
        raise NotImplementedError

    def list_orders(self):
        raise NotImplementedError

    def create_order(self, name, email, items, city=None):
        raise NotImplementedError


class SqlOrderStore(OrderStore):
    """Orders in SQL. Two databases, one code path:
      * SQLite file    (default, local laptop; no setup)
      * PostgreSQL     (when DATABASE_URL is set, for example Neon on Vercel; orders persist)
    """
    supports_admin = True

    def __init__(self, path=None, database_url=None):
        self._lock = threading.Lock()
        self.url = database_url
        self.pg = bool(database_url)
        if self.pg:
            with self._session() as conn:
                conn.execute(_SCHEMA)
        else:
            self.path = self._open_first_writable(path)
        self._seed_if_empty()

    # ------------------------------------------------------------ setup
    @staticmethod
    def _open_first_writable(path):
        """Use ORDERS_DB, then data/orders.db, then /tmp (read-only hosts like Vercel)."""
        root = Path(__file__).resolve().parent.parent.parent
        candidates = [path, os.environ.get("ORDERS_DB"),
                      root / "data" / "orders.db", Path("/tmp/shopease_orders.db")]
        for candidate in candidates:
            if not candidate:
                continue
            try:
                Path(candidate).parent.mkdir(parents=True, exist_ok=True)
                conn = sqlite3.connect(str(candidate))
                conn.execute(_SCHEMA)
                columns = [r[1] for r in conn.execute("PRAGMA table_info(orders)")]
                if "auto" not in columns:                 # database made by the first version
                    conn.execute("ALTER TABLE orders ADD COLUMN auto INTEGER NOT NULL DEFAULT 0")
                conn.commit()
                conn.close()
                return str(candidate)
            except (sqlite3.Error, OSError):
                continue
        raise RuntimeError("No writable location for the orders database.")

    @contextmanager
    def _session(self):
        """One short connection per operation (right for serverless hosts)."""
        if self.pg:
            import psycopg
            from psycopg.rows import dict_row
            conn = psycopg.connect(self.url, row_factory=dict_row, connect_timeout=10)
        else:
            conn = sqlite3.connect(self.path)
            conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _q(self, conn, sql, params=()):
        """Run SQL written with ? placeholders on either database."""
        return conn.execute(sql.replace("?", "%s") if self.pg else sql, params)

    @staticmethod
    def _to_order(row):
        return {
            "id": row["id"], "name": row["name"], "email": row["email"],
            "status": row["status"], "placed_at": row["placed_at"], "city": row["city"],
            "carrier": row["carrier"], "tracking_number": row["tracking"], "eta": row["eta"],
            "total": float(row["total"]), "currency": CURRENCY,
            "items": json.loads(row["items_json"]), "events": json.loads(row["events_json"]),
            "auto": bool(row["auto"]),
        }

    _INSERT = ("INSERT INTO orders (id,name,email,status,placed_at,city,carrier,tracking,"
               "eta,total,items_json,events_json,auto) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)")

    def _seed_if_empty(self):
        with self._lock, self._session() as conn:
            if self._q(conn, "SELECT COUNT(*) AS n FROM orders").fetchone()["n"]:
                return
            self._seed(conn)

    def _seed(self, conn):
        for o in _sample_orders():
            self._q(conn, self._INSERT + " ON CONFLICT (id) DO NOTHING",
                    (o["id"], o["name"], o["email"], o["status"], o["placed_at"], o["city"],
                     o["carrier"], o["tracking"], o["eta"], o["total"],
                     json.dumps(o["items"]), json.dumps(o["events"]), 0))

    def reset_demo(self):
        """Delete every order and restore the sample orders (for repeating the demo)."""
        with self._lock, self._session() as conn:
            self._q(conn, "DELETE FROM orders")
            self._seed(conn)

    # ------------------------------------------------------------ progress
    @staticmethod
    def _advance(order, now=None):
        """Move a shop order forward according to how old it is. Returns True if it changed."""
        if not order["auto"] or order["status"] in ("delivered", "cancelled"):
            return False
        now = now or _now()
        minutes = stage_minutes()
        placed = datetime.fromisoformat(order["placed_at"])
        steps = int((now - placed).total_seconds() // (minutes * 60))
        current = STAGES.index(order["status"])
        target = min(steps, len(STAGES) - 1)
        if target <= current:
            return False
        for idx in range(current + 1, target + 1):
            stage = STAGES[idx]
            when = placed + timedelta(minutes=minutes * idx)
            order["status"] = stage
            order["events"].append({"ts": _iso(when), "status": stage,
                                    "note": STAGE_NOTES[stage]})
            if stage == "shipped":
                order["carrier"] = "ShopEase Express"
                order["tracking_number"] = "SEX" + str(
                    int(hashlib.sha1(order["id"].encode()).hexdigest(), 16) % 10**8).zfill(8)
                order["eta"] = (when + timedelta(days=3)).date().isoformat()
            if stage == "out_for_delivery":
                order["eta"] = when.date().isoformat()
            if stage == "delivered":
                order["eta"] = None
        return True

    def _load(self, conn, order_id):
        """Fetch one order, bringing it up to date first."""
        row = self._q(conn, "SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
        if not row:
            return None
        order = self._to_order(row)
        if self._advance(order):
            self._save(conn, order)
        return order

    # ------------------------------------------------------------ reads
    def get(self, order_id):
        with self._lock, self._session() as conn:
            return self._load(conn, order_id)

    def list_orders(self):
        with self._lock, self._session() as conn:
            ids = [r["id"] for r in
                   self._q(conn, "SELECT id FROM orders ORDER BY placed_at DESC").fetchall()]
            return [self._load(conn, i) for i in ids]

    # ------------------------------------------------------------ writes
    def _save(self, conn, order):
        self._q(conn, "UPDATE orders SET status=?, eta=?, carrier=?, tracking=?, auto=?, "
                      "events_json=? WHERE id=?",
                (order["status"], order["eta"], order["carrier"], order["tracking_number"],
                 int(order["auto"]), json.dumps(order["events"]), order["id"]))

    def update_status(self, order_id, status, note=None):
        """Used by the shop admin. A manual change switches off automatic progress."""
        if status not in STATUS_LABELS:
            raise ValueError(f"Unknown status: {status}")
        with self._lock, self._session() as conn:
            order = self._load(conn, order_id)
            if order is None:
                return None
            order["status"] = status
            order["auto"] = False
            if status == "delivered":
                order["eta"] = None
            order["events"].append({"ts": _iso(_now()), "status": status,
                                    "note": note or STATUS_LABELS[status]})
            self._save(conn, order)
        return order

    def cancel(self, order_id):
        with self._lock, self._session() as conn:
            order = self._load(conn, order_id)
            if order is None:
                return False, "not_found"
            if order["status"] not in CANCELLABLE:
                return False, order["status"]
            order["status"] = "cancelled"
            order["eta"] = None
            order["events"].append({"ts": _iso(_now()), "status": "cancelled",
                                    "note": "Cancelled by the customer through the chatbot"})
            self._save(conn, order)
        return True, order

    @staticmethod
    def _is_duplicate_key(err):
        return isinstance(err, sqlite3.IntegrityError) or type(err).__name__ == "UniqueViolation"

    def create_order(self, name, email, items, city=None, auto=False):
        """items: [{'name': str, 'qty': int, 'price': float}]. auto=True: moves through the
        stages by itself (used for orders placed in the shop page)."""
        clean = [{"name": str(i["name"])[:80], "qty": max(1, int(i["qty"])),
                  "price": round(float(i["price"]), 2)} for i in items]
        if not clean:
            raise ValueError("An order needs at least one item.")
        total = round(sum(i["qty"] * i["price"] for i in clean), 2)
        now = _now()
        events = [{"ts": _iso(now), "status": "processing", "note": "Order placed"}]
        for _attempt in range(5):              # two customers at once may pick the same number
            try:
                with self._lock, self._session() as conn:
                    numbers = [int(r["id"][3:]) for r in
                               self._q(conn, "SELECT id FROM orders").fetchall()
                               if r["id"][3:].isdigit()]
                    order_id = f"SE-{max(numbers, default=100000) + 1}"
                    self._q(conn, self._INSERT,
                            (order_id, name[:80], email[:120], "processing", _iso(now),
                             (city or "")[:60], None, None,
                             (now + timedelta(days=4)).date().isoformat(), total,
                             json.dumps(clean), json.dumps(events), int(auto)))
                return self.get(order_id)
            except Exception as err:
                if not self._is_duplicate_key(err):
                    raise
        raise RuntimeError("Could not create the order. Please try again.")


SqliteOrderStore = SqlOrderStore          # name used by the tests and older code


# ====================================================================== sample data
def _sample_orders():
    """Fictional orders. Dates are relative to 'now' so the demo always looks current."""
    now = _now()

    def ago(**kw):
        return _iso(now - timedelta(**kw))

    def ev(status, note, **kw):
        return {"ts": ago(**kw), "status": status, "note": note}

    def item(name, qty, price):
        return {"name": name, "qty": qty, "price": price}

    def total(items):
        return round(sum(i["qty"] * i["price"] for i in items), 2)

    rows = []

    def add(oid, name, email, status, placed, city, carrier, tracking, eta_days, items, events):
        rows.append({"id": oid, "name": name, "email": email, "status": status,
                     "placed_at": placed, "city": city, "carrier": carrier,
                     "tracking": tracking,
                     "eta": (now + timedelta(days=eta_days)).date().isoformat()
                            if eta_days is not None else None,
                     "total": total(items), "items": items, "events": events})

    add("SE-123456", "Demo Customer", "demo@example.com", "shipped", ago(days=2), "Islamabad",
        "ShopEase Express", "SEX90017234", 2,
        [item("Wireless Earbuds", 1, 49.99), item("Phone Case", 2, 9.50)],
        [ev("processing", "Order placed", days=2),
         ev("packed", "Packed at our warehouse", days=1, hours=18),
         ev("shipped", "Handed to ShopEase Express", days=1, hours=2)])
    add("SE-100101", "Ayesha Khan", "ayesha.khan@example.com", "processing", ago(minutes=20),
        "Lahore", None, None, 4,
        [item("Cotton T-Shirt (M)", 2, 14.00)],
        [ev("processing", "Order placed", minutes=20)])
    add("SE-100102", "Bilal Ahmed", "bilal.ahmed@example.com", "packed", ago(hours=6),
        "Karachi", None, None, 3,
        [item("Backpack", 1, 39.90)],
        [ev("processing", "Order placed", hours=6), ev("packed", "Packed, waiting for pickup", hours=1)])
    add("SE-100103", "Sara Malik", "sara.malik@example.com", "out_for_delivery", ago(days=4),
        "Rawalpindi", "SwiftCourier", "SWC55120948", 0,
        [item("Bluetooth Speaker", 1, 59.00)],
        [ev("processing", "Order placed", days=4), ev("packed", "Packed", days=3, hours=20),
         ev("shipped", "Handed to SwiftCourier", days=3), ev("out_for_delivery", "Out for delivery", hours=3)])
    add("SE-100104", "Hamza Ali", "hamza.ali@example.com", "delivered", ago(days=7),
        "Peshawar", "ShopEase Express", "SEX90011876", None,
        [item("Water Bottle", 1, 12.50), item("Notebook Pack", 3, 4.20)],
        [ev("processing", "Order placed", days=7), ev("packed", "Packed", days=6, hours=20),
         ev("shipped", "Handed to ShopEase Express", days=6), ev("delivered", "Delivered", days=2)])
    add("SE-100105", "Fatima Noor", "fatima.noor@example.com", "cancelled", ago(days=3),
        "Multan", None, None, None,
        [item("Desk Lamp", 1, 24.00)],
        [ev("processing", "Order placed", days=3),
         ev("cancelled", "Cancelled by the customer", days=3)])
    add("SE-100106", "Usman Tariq", "usman.tariq@example.com", "shipped", ago(days=1, hours=6),
        "Faisalabad", "SwiftCourier", "SWC55127710", 3,
        [item("Running Shoes (42)", 1, 74.99)],
        [ev("processing", "Order placed", days=1, hours=6), ev("packed", "Packed", days=1),
         ev("shipped", "Handed to SwiftCourier", hours=8)])
    return rows
