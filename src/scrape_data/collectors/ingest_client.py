from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass

from scrape_data.collectors.outbox import OutboxEnvelope
from scrape_data.collectors.signing import build_signature, serialize_payload

_ALLOW_INSECURE_HTTP_ENV = "SCRAPE_DATA_ALLOW_INSECURE_HTTP"
_INGEST_SHARED_SECRET_ENV = "SCRAPE_DATA_INGEST_SHARED_SECRET"


@dataclass(slots=True)
class IngestionResponse:
    request_id: str
    inserted: dict[str, int]
    cursor_safe: bool
    chunk_complete: bool = True
    batch_complete: bool = True


class IngestionApiClient:
    def __init__(self, *, base_url: str, timeout_seconds: float = 30.0) -> None:
        self.base_url = _normalize_ingest_url(base_url)
        self.timeout_seconds = timeout_seconds

    def send(self, envelope: OutboxEnvelope) -> IngestionResponse:
        body = serialize_payload(envelope.body)
        request = urllib.request.Request(
            self.base_url + "/v1/ingestion/payloads",
            data=body,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "X-Request-Id": envelope.request_id,
                "X-Idempotency-Key": envelope.idempotency_key,
                "X-Signature": build_signature(secret=_ingest_shared_secret(), payload=body),
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"ingestion API request failed with {exc.code}: {detail}") from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(f"ingestion API connection failed: {exc.reason}") from exc
        inserted = payload.get("inserted")
        if not isinstance(inserted, dict):
            raise RuntimeError("ingestion API response missing inserted counts")
        cursor_safe = bool(payload.get("cursor_safe"))
        return IngestionResponse(
            request_id=str(payload.get("request_id") or envelope.request_id),
            inserted={str(k): int(v) for k, v in inserted.items()},
            cursor_safe=cursor_safe,
            chunk_complete=bool(payload.get("chunk_complete", True)),
            batch_complete=bool(payload.get("batch_complete", True)),
        )


def _normalize_ingest_url(base_url: str) -> str:
    trimmed = base_url.rstrip("/")
    if trimmed.startswith("https://"):
        return trimmed
    if trimmed.startswith("http://127.0.0.1") or trimmed.startswith("http://localhost"):
        return trimmed
    if trimmed.startswith("http://") and os.environ.get(_ALLOW_INSECURE_HTTP_ENV, "").strip().lower() in {"1", "true", "yes", "on"}:
        return trimmed
    raise RuntimeError(
        "SCRAPE_DATA_INGEST_URL must use https:// in non-local environments unless "
        "SCRAPE_DATA_ALLOW_INSECURE_HTTP is enabled"
    )


def _ingest_shared_secret() -> str:
    secret = os.environ.get(_INGEST_SHARED_SECRET_ENV, "").strip()
    if secret:
        return secret
    raise RuntimeError(f"set {_INGEST_SHARED_SECRET_ENV} before running scrape-data push")
