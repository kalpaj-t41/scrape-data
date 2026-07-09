"""Backward-compat shim — central_store now lives in scrape_data.central_store."""

from scrape_data.central_store import CentralStore

__all__ = ["CentralStore"]
