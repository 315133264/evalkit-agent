"""Compatibility adapter: HTTP and other modules should use service.py."""
from service import create_order, get_order, list_orders, serialize

__all__ = ["create_order", "get_order", "list_orders", "serialize"]
