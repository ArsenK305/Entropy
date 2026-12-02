"""HTTP behavior for the scoped RAG search route."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from sqlalchemy.exc import OperationalError

from entropy_app import rag
from entropy_app.rag_http import handle_rag_search


class _Store:
    def __init__(self, *, fail: bool = False) -> None:
        self.events: list[tuple[object, ...]] = []
        self.fail = fail

    def add_observability_event(self, *args: object) -> bool:
        self.events.append(args)
        if self.fail:
            raise OperationalError("INSERT", {}, RuntimeError("database details"))
        return True


class _Handler:
    def __init__(self, store: _Store | None = None) -> None:
        self.response: tuple[dict, int] | None = None
        self.store = store or _Store()

    def _read_json(self, max_bytes: int = 64_000) -> object:
        return {"scope": "career", "question": "private vacancy text"}

    def _get_store(self) -> _Store:
        return self.store

    def _json(self, payload: dict, status: int = 200) -> None:
        self.response = payload, status


class RagHttpTests(unittest.TestCase):
    def test_observability_failure_does_not_hide_result_or_log_user_content(self) -> None:
        result = {"ok": True, "scope": "career", "results": []}
        handler = _Handler(_Store(fail=True))

        with (
            patch("entropy_app.rag_http.rag.search", return_value=result),
            patch("entropy_app.rag_http.logger.warning") as warning,
        ):
            handle_rag_search(handler)

        self.assertEqual(handler.response, (result, 200))
        warning.assert_called_once()
        message = warning.call_args.args[0] % warning.call_args.args[1:]
        self.assertIn("scope=career", message)
        self.assertIn("error_type=OperationalError", message)
        self.assertNotIn("private vacancy text", message)
        self.assertNotIn("database details", message)

    def test_upstream_failure_is_recorded_without_private_error_details(self) -> None:
        handler = _Handler()

        with patch(
            "entropy_app.rag_http.rag.search",
            side_effect=rag.RagError("private endpoint details"),
        ):
            handle_rag_search(handler)

        self.assertEqual(handler.response[1], 502)
        self.assertEqual(len(handler.store.events), 1)
        event = handler.store.events[0]
        self.assertEqual(event[2:4], ("rag.search.failed", "failed"))
        self.assertIn("временно недоступен", event[4])
        self.assertNotIn("private vacancy text", event[4])
        self.assertNotIn("private endpoint details", event[4])

    def test_upstream_http_status_is_visible_in_argus_and_logs_are_sanitized(self) -> None:
        handler = _Handler()
        error = rag.RagError(
            "private endpoint and response details",
            failure_code="http_status",
            upstream_status=500,
        )

        with (
            patch("entropy_app.rag_http.rag.search", side_effect=error),
            patch("entropy_app.rag_http.logger.warning") as warning,
        ):
            handle_rag_search(handler)

        self.assertEqual(handler.response[1], 502)
        self.assertEqual(len(handler.store.events), 1)
        detail = handler.store.events[0][4]
        self.assertIn("n8n вернул HTTP 500", detail)
        self.assertNotIn("private endpoint", detail)
        self.assertNotIn("private vacancy text", detail)
        self.assertEqual(warning.call_count, 1)
        log_message = warning.call_args.args[0] % warning.call_args.args[1:]
        self.assertIn("failure_code=http_status", log_message)
        self.assertIn("upstream_status=500", log_message)
        self.assertNotIn("private endpoint", log_message)
        self.assertNotIn("private vacancy text", log_message)

    def test_upstream_failure_categories_use_safe_argus_details_and_logs(self) -> None:
        failures = (
            ("timeout", "истёк тайм-аут обращения к n8n"),
            ("connection_error", "не удалось подключиться к n8n"),
            ("request_error", "не удалось отправить запрос к n8n"),
            ("response_too_large", "ответ n8n превысил допустимый размер"),
            ("invalid_json", "n8n вернул некорректный JSON"),
            ("invalid_response", "n8n вернул ответ неверного формата"),
            ("unknown_failure", "поиск временно недоступен"),
        )

        for failure_code, expected_detail in failures:
            with self.subTest(failure_code=failure_code):
                handler = _Handler()
                error = rag.RagError(
                    "private endpoint https://n8n.example/?token=secret; raw body: private response",
                    failure_code=failure_code,
                )
                with (
                    patch("entropy_app.rag_http.rag.search", side_effect=error),
                    patch("entropy_app.rag_http.logger.warning") as warning,
                ):
                    handle_rag_search(handler)

                self.assertEqual(handler.response[1], 502)
                self.assertEqual(len(handler.store.events), 1)
                detail = handler.store.events[0][4]
                self.assertIn(expected_detail, detail)
                self.assertNotIn("https://", detail)
                self.assertNotIn("token", detail)
                self.assertNotIn("private", detail)

                warning.assert_called_once()
                log_message = warning.call_args.args[0] % warning.call_args.args[1:]
                self.assertIn("failure_code=", log_message)
                self.assertNotIn("https://", log_message)
                self.assertNotIn("token", log_message)
                self.assertNotIn("private", log_message)

    def test_missing_configuration_is_recorded(self) -> None:
        handler = _Handler()

        with (
            patch("entropy_app.rag_http.rag.search", side_effect=rag.RagNotConfigured()),
            patch("entropy_app.rag_http.rag.configured", return_value=False),
        ):
            handle_rag_search(handler)

        self.assertEqual(handler.response[1], 503)
        self.assertEqual(len(handler.store.events), 1)
        event = handler.store.events[0]
        self.assertEqual(event[2:4], ("rag.search.failed", "failed"))
        self.assertIn("не настроен", event[4])
        self.assertNotIn("private vacancy text", event[4])

    def test_empty_search_is_a_completed_empty_event(self) -> None:
        result = {"ok": True, "scope": "career", "results": []}
        handler = _Handler()

        with patch("entropy_app.rag_http.rag.search", return_value=result):
            handle_rag_search(handler)

        self.assertEqual(handler.response, (result, 200))
        self.assertEqual(len(handler.store.events), 1)
        event = handler.store.events[0]
        self.assertEqual(event[2:4], ("rag.search.empty", "completed"))
        self.assertNotIn("private vacancy text", event[4])


if __name__ == "__main__":
    unittest.main()
