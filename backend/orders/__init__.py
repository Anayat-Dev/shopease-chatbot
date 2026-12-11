"""
backend/orders
Chooses where order data comes from, using the ORDER_BACKEND environment variable:
  local        (default)  the built-in ShopEase order database: a SQLite file, or PostgreSQL
                          when DATABASE_URL (or POSTGRES_URL) is set
  woocommerce             a real WooCommerce shop (needs WC_URL, WC_KEY, WC_SECRET)
"""
import os

from backend.orders.store import (CANCELLABLE, CURRENCY, STATUS_LABELS, OrderStore, SqlOrderStore,
                                  SqliteOrderStore)

_store = None


def get_store():
    global _store
    if _store is None:
        backend = os.environ.get("ORDER_BACKEND", "local").lower()
        if backend == "woocommerce":
            from backend.orders.adapters import WooCommerceStore
            _store = WooCommerceStore()
        else:
            url = os.environ.get("DATABASE_URL") or os.environ.get("POSTGRES_URL")
            _store = SqlOrderStore(database_url=url) if url else SqlOrderStore()
    return _store


__all__ = ["get_store", "OrderStore", "SqlOrderStore", "SqliteOrderStore", "STATUS_LABELS", "CANCELLABLE", "CURRENCY"]
