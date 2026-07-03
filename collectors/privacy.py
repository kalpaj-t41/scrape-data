import hashlib
import hmac
import os


_AI_TITLE_SECRET_ENV = "SCRAPE_DATA_AI_TITLE_SECRET"
_AI_TITLE_SECRET_FALLBACK = "scrape-data-ai-title-secret"


def protect_ai_title(title: str | None) -> str | None:
    """Convert a raw AI title into a stable protected token for storage/display."""
    if title is None:
        return None
    normalized = " ".join(str(title).split()).strip()
    if not normalized:
        return None
    if normalized.startswith("enc:"):
        return normalized
    secret = os.environ.get(_AI_TITLE_SECRET_ENV, _AI_TITLE_SECRET_FALLBACK).encode("utf-8")
    digest = hmac.new(secret, normalized.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"enc:{digest}"
