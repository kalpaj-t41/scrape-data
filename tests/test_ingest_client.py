from __future__ import annotations

import io
import json
import urllib.error
import unittest
from unittest import mock
from pathlib import Path

from scrape_data.collectors.ingest_client import IngestionApiClient
from scrape_data.collectors.outbox import OutboxEnvelope
from scrape_data.collectors.signing import build_signature


class IngestClientTest(unittest.TestCase):
    @staticmethod
    def _envelope() -> OutboxEnvelope:
        return OutboxEnvelope(
            request_id="request-1",
            idempotency_key="idem-1",
            path=Path("/tmp/outbox.json"),
            body={
                "client_version": "0.1.0",
                "sent_at": "2026-08-06T10:00:00Z",
                "developers": [],
                "payload": {
                    "session_metas": [],
                    "turn_events": [],
                    "busy_segments": [],
                    "facets": {},
                    "app_state": {},
                    "plans": {},
                    "agent_tasks": {},
                },
            },
            created_at="2026-08-06T10:00:00Z",
        )

    def test_ingest_client_signs_exact_transmitted_body(self):
        captured = {}

        class _FakeResponse:
            def __init__(self, body: dict) -> None:
                self._body = json.dumps(body).encode("utf-8")

            def read(self) -> bytes:
                return self._body

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

        def _fake_urlopen(request, timeout):
            captured["data"] = request.data
            captured["signature"] = request.headers["X-signature"]
            captured["timeout"] = timeout
            return _FakeResponse(
                {
                    "request_id": "request-1",
                    "inserted": {"session_metas": 1},
                    "cursor_safe": True,
                }
            )

        with mock.patch.dict("os.environ", {"SCRAPE_DATA_INGEST_SHARED_SECRET": "shared-secret"}, clear=False):
            with mock.patch("urllib.request.urlopen", _fake_urlopen):
                response = IngestionApiClient(base_url="https://ingest.example.com").send(self._envelope())

        self.assertTrue(response.cursor_safe)
        self.assertEqual(captured["signature"], build_signature(secret="shared-secret", payload=captured["data"]))
        self.assertEqual(
            captured["data"].decode("utf-8"),
            '{"client_version":"0.1.0","developers":[],"payload":{"agent_tasks":{},"app_state":{},"busy_segments":[],"facets":{},"plans":{},"session_metas":[],"turn_events":[]},"sent_at":"2026-08-06T10:00:00Z"}',
        )

    def test_ingest_client_requires_shared_secret(self):
        with mock.patch.dict("os.environ", {}, clear=True):
            with self.assertRaisesRegex(RuntimeError, "SCRAPE_DATA_INGEST_SHARED_SECRET"):
                IngestionApiClient(base_url="https://ingest.example.com").send(self._envelope())

    def test_ingest_client_surfaces_http_errors(self):
        def _fake_urlopen(request, timeout):
            raise urllib.error.HTTPError(
                url=request.full_url,
                code=403,
                msg="Forbidden",
                hdrs=None,
                fp=io.BytesIO(b'{"detail":"forbidden"}'),
            )

        with mock.patch.dict("os.environ", {"SCRAPE_DATA_INGEST_SHARED_SECRET": "shared-secret"}, clear=False):
            with mock.patch("urllib.request.urlopen", _fake_urlopen):
                with self.assertRaisesRegex(RuntimeError, "403"):
                    IngestionApiClient(base_url="https://ingest.example.com").send(self._envelope())


if __name__ == "__main__":
    unittest.main()
