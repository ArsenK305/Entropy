import hashlib
import http.client
import io
import json
import os
import signal
import socket
import tempfile
import threading
import unittest
from concurrent.futures import Future
from datetime import datetime, timezone
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from unittest.mock import Mock, patch

from sqlalchemy.exc import OperationalError

from app import (
    AUTH_REQUIRED_HEADER,
    API_CONTRACT_HEADER,
    API_CONTRACT_VERSION,
    EntropyHandler,
    RequestBodyError,
    _claim_chat_turn,
    _dispatch_queued_chat_turn_jobs,
    _release_chat_turn,
    load_project_context,
    main,
    project_context_sources,
    run_turn,
)
from entropy_app.observability_http import utc_day_start as _utc_day_start
from entropy_app.auth import AuthService
from entropy_app.database import create_database_engine
from entropy_app.login_rate_limit import LoginAttemptLimiter
from entropy_app.store import IdempotencyConflict
from entropy_app.workspace_agent_events import EVENT_PATH, WorkspaceAgentEventReporter
from tests.database_support import copy_migrated_database, temporary_test_directory


class UnavailableStore:
    def list_conversations(self):
        raise OperationalError("SELECT 1", {}, RuntimeError("database details"))

    def get_conversation(self, conversation_id):
        del conversation_id
        raise OperationalError("SELECT 1", {}, RuntimeError("database details"))

    def conversation_exists(self, conversation_id):
        del conversation_id
        raise OperationalError("SELECT 1", {}, RuntimeError("database details"))


class UnavailableTaskStore:
    def get_task(self, task_id):
        del task_id
        raise OperationalError("SELECT 1", {}, RuntimeError("database details"))


class RecentListIndependentConversationStore:
    def get_conversation(self, conversation_id):
        if conversation_id != "older-conversation":
            return None
        return {
            "id": conversation_id,
            "title": "Old saved chat",
            "created_at": "2000-01-01T00:00:00+00:00",
            "updated_at": "2000-01-01T00:00:00+00:00",
        }

    def list_conversation_messages(self, conversation_id):
        return [{"speaker": "Kars", "body": f"History for {conversation_id}"}]

    def list_conversations(self):
        raise AssertionError("Conversation history must not load the recent list")


class ConversationHistoryStore:
    def list_conversation_page(self, workspace, cursor):
        if workspace == "career" and cursor is None:
            return ([{
                "id": "entropy-career-older",
                "title": "Older career analysis",
                "created_at": "2026-11-01T00:00:00+00:00",
                "updated_at": "2026-11-02T00:00:00+00:00",
            }], True)
        return ([], False)


class OrderStore:
    def __init__(self):
        self.events = []
        self.orders_by_request_id = {}
        self.create_calls = 0

    def create_order(
        self, order_id, product_id, product_name, source,
        request_id=None, dispatch_requested=False,
    ):
        self.create_calls += 1
        if request_id and request_id in self.orders_by_request_id:
            existing = self.orders_by_request_id[request_id]
            if existing["product_id"] != product_id:
                raise IdempotencyConflict("Request ID was reused for another product.")
            return existing, False
        order = {
            "id": order_id,
            "product_id": product_id,
            "product_name": product_name,
            "status": "submitted",
            "source": source,
        }
        if request_id:
            self.orders_by_request_id[request_id] = order
        if dispatch_requested:
            self.events.append(((order_id, "n8n", "workflow.dispatch_queued", "waiting", "Queued."), {}))
        return order, True

    def add_observability_event(self, *args, **kwargs):
        self.events.append((args, kwargs))


class AppStateTests(unittest.TestCase):
    def setUp(self):
        # Memory-source tests must never read the developer's career database.
        tracker = patch("app.STORE.career_tracker_context_snapshot", return_value={
            "actions": [], "follow_ups": [],
            "more_actions": False, "more_follow_ups": False,
        })
        tracker.start()
        self.addCleanup(tracker.stop)

    def _server(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), EntropyHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join, timeout=2)
        self.addCleanup(server.shutdown)
        return server

    def test_json_body_read_times_out_and_closes_the_request(self):
        handler = object.__new__(EntropyHandler)
        handler.headers = {"Content-Length": "12"}
        handler.connection = Mock()
        handler.connection.gettimeout.return_value = None
        handler.rfile = Mock()
        handler.rfile.read.side_effect = TimeoutError("slow request body")
        handler.close_connection = False

        with self.assertRaises(RequestBodyError) as error:
            handler._read_json()

        self.assertEqual(error.exception.status, 408)
        self.assertTrue(handler.close_connection)
        handler.rfile.read.assert_called_once_with(12)
        self.assertEqual(handler.connection.settimeout.call_count, 2)

    def test_json_body_rejects_transfer_encoding_and_closes_the_connection(self):
        handler = object.__new__(EntropyHandler)
        handler.headers = {"Transfer-Encoding": "chunked", "Content-Length": "0"}
        handler.rfile = Mock()
        handler.close_connection = False

        with self.assertRaisesRegex(RequestBodyError, "Transfer-Encoding"):
            handler._read_json()

        self.assertTrue(handler.close_connection)
        handler.rfile.read.assert_not_called()

    def test_json_body_rejects_duplicate_content_length_headers(self):
        handler = object.__new__(EntropyHandler)
        handler.headers = http.client.parse_headers(io.BytesIO(
            b"Content-Length: 0\r\nContent-Length: 12\r\n\r\n"
        ))
        handler.rfile = Mock()
        handler.close_connection = False

        with self.assertRaisesRegex(RequestBodyError, "Multiple Content-Length"):
            handler._read_json()

        self.assertTrue(handler.close_connection)
        handler.rfile.read.assert_not_called()

    def test_main_does_not_recover_saved_work_when_the_http_port_is_occupied(self):
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            occupied_port = listener.getsockname()[1]
            with (
                patch.dict(os.environ, {
                    "ENTROPY_HOST": "127.0.0.1",
                    "ENTROPY_PORT": str(occupied_port),
                }),
                patch("app.STORE") as store,
            ):
                with self.assertRaises(OSError):
                    main()

        store.interrupt_incomplete_work.assert_not_called()

    def test_main_checks_telegram_configuration_before_recovering_saved_work(self):
        with (
            patch.dict(os.environ, {
                "ENTROPY_HOST": "127.0.0.1",
                "ENTROPY_PORT": "0",
            }),
            patch("app.TelegramBotPoller.from_environment", side_effect=RuntimeError("invalid config")),
            patch("app.STORE") as store,
            patch("app.WORKERS"),
            patch("app.DATABASE_ENGINE.dispose"),
        ):
            with self.assertRaisesRegex(RuntimeError, "invalid config"):
                main()

        store.interrupt_incomplete_work.assert_not_called()

    def test_main_cleans_up_and_waits_for_workers_after_sigterm(self):
        registered_handlers = []
        previous_handler = object()
        cleanup_order = []
        server = Mock()
        outbox_worker = Mock()
        workers = Mock()
        server.server_close.side_effect = lambda: cleanup_order.append("server")
        outbox_worker.stop.side_effect = lambda: cleanup_order.append("outbox")

        def register_signal_handler(signum, handler):
            if signum == signal.SIGTERM and callable(handler):
                registered_handlers.append(handler)
            return previous_handler

        def serve_until_sigterm():
            registered_handlers[0](signal.SIGTERM, None)

        server.serve_forever.side_effect = serve_until_sigterm
        workers.shutdown.side_effect = lambda **_kwargs: cleanup_order.append("workers")

        with (
            patch.dict(os.environ, {
                "ENTROPY_HOST": "127.0.0.1",
                "ENTROPY_PORT": "0",
            }),
            patch("app.signal.signal", side_effect=register_signal_handler),
            patch("app.ThreadingHTTPServer", return_value=server),
            patch("app.N8nOutboxWorker", return_value=outbox_worker),
            patch("app.TelegramBotPoller.from_environment", return_value=None),
            patch("app.STORE") as store,
            patch("app._dispatch_queued_chat_turn_jobs", return_value=0),
            patch("app.WORKERS", workers),
            patch(
                "app.DATABASE_ENGINE.dispose",
                side_effect=lambda: cleanup_order.append("database"),
            ),
            patch("builtins.print"),
        ):
            main()

        self.assertEqual(len(registered_handlers), 1)
        store.interrupt_incomplete_work.assert_called_once_with()
        outbox_worker.start.assert_called_once_with()
        outbox_worker.stop.assert_called_once_with()
        server.server_close.assert_called_once_with()
        workers.shutdown.assert_called_once_with(wait=True, cancel_futures=True)
        self.assertEqual(cleanup_order, ["outbox", "server", "workers", "database"])

    def test_slow_json_body_receives_http_408(self):
        with patch.object(EntropyHandler, "REQUEST_BODY_TIMEOUT_SECONDS", 0.05):
            server = self._server()
            with socket.create_connection(("127.0.0.1", server.server_port), timeout=2) as client:
                client.sendall(
                    b"POST /api/chat HTTP/1.1\r\n"
                    b"Host: localhost\r\n"
                    b"Content-Type: application/json\r\n"
                    b"Content-Length: 12\r\n"
                    b"Connection: close\r\n\r\n"
                )
                response = bytearray()
                while chunk := client.recv(4096):
                    response.extend(chunk)

        self.assertIn(b"408", bytes(response).split(b"\r\n", maxsplit=1)[0])
        self.assertIn("Не удалось прочитать запрос".encode("utf-8"), response)

    def test_request_access_logs_omit_query_string_values(self):
        messages = []
        handler = SimpleNamespace(
            command="GET",
            path="/api/career/applications?search=Private+company",
            request_version="HTTP/1.1",
            log_message=lambda format_string, *args: messages.append(format_string % args),
        )

        EntropyHandler.log_request(handler, 200, 42)

        self.assertEqual(messages, ['"GET /api/career/applications HTTP/1.1" 200 42'])
        self.assertNotIn("Private", messages[0])

    def test_access_log_uses_client_ip_without_reverse_lookup(self):
        def fail_if_reverse_dns_is_used():
            raise AssertionError("access logging must not resolve client hostnames")

        handler = SimpleNamespace(
            client_address=("127.0.0.1", 8765),
            address_string=fail_if_reverse_dns_is_used,
        )

        with patch("builtins.print") as log_output:
            EntropyHandler.log_message(handler, "%s", "GET /health HTTP/1.1")

        log_output.assert_called_once()
        self.assertIn("127.0.0.1", log_output.call_args.args[0])

    def test_failed_turn_hides_exception_details_from_messages_and_turn_state(self):
        store = SimpleNamespace(
            claim_chat_turn_job=lambda _turn_id: None,
            list_conversation_context=lambda *_args: [],
            fail_chat_turn=Mock(),
            add_observability_event=Mock(),
        )
        private_detail = "secret-token-and-private-provider-response"

        with (
            patch("app.STORE", store),
            patch("app.AGENTS") as agents,
            patch("app.load_project_context", return_value=""),
        ):
            agents.route_message.side_effect = RuntimeError(private_detail)
            run_turn("turn-safe-error", "conversation-safe-error", "hello")

        failure = store.fail_chat_turn.call_args
        message = failure.args[3]
        self.assertIn("Не удалось обработать запрос", message)
        self.assertNotIn(private_detail, message)
        store.fail_chat_turn.assert_called_once_with(
            "turn-safe-error",
            "conversation-safe-error",
            "RuntimeError",
            message,
            task_id=None,
        )
        store.add_observability_event.assert_called_once_with(
            "turn-safe-error",
            "entropy",
            "chat.turn.failed",
            "failed",
            "Обработка сообщения не завершена (RuntimeError).",
            idempotency_key="chat.turn.failed:turn-safe-error",
        )

    def test_task_creation_failure_does_not_mark_a_missing_task_failed(self):
        store = Mock()
        store.list_conversation_context.return_value = []
        store.get_task.return_value = None
        store.create_task.side_effect = RuntimeError("private provider response")

        with (
            patch("app.STORE", store),
            patch("app.AGENTS") as agents,
            patch("app.load_project_context", return_value=""),
            patch("entropy_app.chat_service.LOGGER.error") as error_log,
        ):
            agents.route_message.return_value = {
                "delegate_to_veltrics": True,
                "reply": "Передаю задачу.",
            }
            run_turn("turn-create-task-error", "conversation-create-task-error", "hello")

        self.assertEqual(
            store.fail_chat_turn.call_args.args[3],
            "Не удалось обработать запрос. Попробуй ещё раз; "
            "если ошибка повторится, проверь настройки и события Argus.",
        )
        self.assertIsNone(store.fail_chat_turn.call_args.kwargs["task_id"])
        store.set_task_status.assert_not_called()
        store.add_event.assert_not_called()
        store.set_turn_status.assert_not_called()
        self.assertNotIn("private provider response", repr(error_log.call_args_list))

    def test_chat_failure_uses_atomic_store_operation_for_delegated_task(self):
        store = Mock()
        store.list_conversation_context.return_value = []
        store.add_event.side_effect = RuntimeError("private event write details")

        with (
            patch("app.STORE", store),
            patch("app.AGENTS") as agents,
            patch("app.load_project_context", return_value=""),
            patch("entropy_app.chat_service.LOGGER.error"),
        ):
            agents.route_message.return_value = {
                "delegate_to_veltrics": True,
                "reply": "Передаю задачу.",
            }
            run_turn("turn-task-failure", "conversation-task-failure", "hello")

        task_id = store.create_task.call_args.args[0]
        store.fail_chat_turn.assert_called_once()
        self.assertEqual(store.fail_chat_turn.call_args.kwargs["task_id"], task_id)
        store.set_task_status.assert_not_called()

    def test_failure_persistence_errors_do_not_escape_the_worker(self):
        store = SimpleNamespace(
            claim_chat_turn_job=lambda _turn_id: None,
            list_conversation_context=lambda *_args: [],
            fail_chat_turn=Mock(side_effect=RuntimeError("private db details")),
            add_observability_event=Mock(side_effect=RuntimeError("private db details")),
        )

        with (
            patch("app.STORE", store),
            patch("app.AGENTS") as agents,
            patch("app.load_project_context", return_value=""),
            patch("entropy_app.chat_service.LOGGER.error") as error_log,
        ):
            agents.route_message.side_effect = RuntimeError("private provider response")
            run_turn("turn-store-failure", "conversation-store-failure", "hello")

        self.assertEqual(error_log.call_count, 3)
        self.assertNotIn("private provider response", repr(error_log.call_args_list))
        self.assertNotIn("private db details", repr(error_log.call_args_list))

    def test_worker_claims_persisted_job_and_saves_terminal_status(self):
        store = Mock()
        store.claim_chat_turn_job.return_value = True
        store.get_chat_turn_status.return_value = "completed"

        with (
            patch("app.STORE", store),
            patch("app.AGENTS", SimpleNamespace()),
            patch("app.process_chat_turn") as process,
            patch("app.load_career_tracker_context", return_value="snapshot") as load_tracker,
        ):
            run_turn("persisted-turn", "conversation", "hello", "career", 900, 700, 500, None, -300)
            self.assertEqual(process.call_args.kwargs["load_career_tracker_context"](), "snapshot")

        process.assert_called_once()
        load_tracker.assert_called_once_with(store, timezone_offset_minutes=-300)
        store.claim_chat_turn_job.assert_called_once_with("persisted-turn")
        store.get_chat_turn_status.assert_called_once_with("persisted-turn")
        store.finish_chat_turn_job.assert_called_once_with("persisted-turn", "completed")

    def test_worker_skips_persisted_job_claimed_by_another_process(self):
        store = Mock()
        store.claim_chat_turn_job.return_value = False

        with (
            patch("app.STORE", store),
            patch("app.AGENTS", SimpleNamespace()),
            patch("app.process_chat_turn") as process,
        ):
            run_turn("already-claimed-turn", "conversation", "hello")

        process.assert_not_called()
        store.get_chat_turn_status.assert_not_called()
        store.finish_chat_turn_job.assert_not_called()

    def test_health_returns_ok_when_database_is_reachable(self):
        server = self._server()

        with patch("app.DATABASE_ENGINE.connect") as connect:
            with urlopen(f"http://127.0.0.1:{server.server_port}/health", timeout=2) as response:
                payload = json.loads(response.read().decode("utf-8"))

        self.assertEqual(response.status, 200)
        self.assertEqual(
            payload,
            {"status": "ok", "database": "ok", "api_contract_version": 5},
        )
        self.assertEqual(response.headers.get(API_CONTRACT_HEADER), str(API_CONTRACT_VERSION))
        connect.assert_called_once()
        connect.return_value.__enter__.return_value.execute.assert_called_once()

    def test_liveness_health_does_not_depend_on_database(self):
        server = self._server()

        with patch(
            "app.DATABASE_ENGINE.connect",
            side_effect=AssertionError("database should not be queried"),
        ) as connect:
            with urlopen(f"http://127.0.0.1:{server.server_port}/health/live", timeout=2) as response:
                payload = json.loads(response.read().decode("utf-8"))

        self.assertEqual(response.status, 200)
        self.assertEqual(payload, {"status": "ok"})
        connect.assert_not_called()

    def test_frontend_routes_explain_when_react_build_is_missing(self):
        server = self._server()
        with tempfile.TemporaryDirectory() as temp_dir:
            missing_build = Path(temp_dir) / "dist"
            with patch("app.BUILT_FRONTEND", missing_build):
                for path in ("/", "/argus", "/miniapp?preview=1"):
                    with self.assertRaises(HTTPError) as response:
                        urlopen(f"http://127.0.0.1:{server.server_port}{path}", timeout=2)

                    self.assertEqual(response.exception.code, 503, path)
                    body = response.exception.read().decode("utf-8")
                    response.exception.close()
                    self.assertIn("Актуальный интерфейс ещё не собран", body, path)
                    self.assertIn("npm run dev", body, path)

    def test_archived_static_prototype_is_not_served_as_a_fallback(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            missing_build = Path(temp_dir) / "dist"
            with patch("app.BUILT_FRONTEND", missing_build):
                server = self._server()

                with self.assertRaises(HTTPError) as response:
                    urlopen(f"http://127.0.0.1:{server.server_port}/app.js", timeout=2)

                self.assertEqual(response.exception.code, 404)
                response.exception.close()

    def test_frontend_routes_serve_the_current_react_build_when_available(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            build_dir = Path(temp_dir) / "dist"
            build_dir.mkdir()
            (build_dir / "index.html").write_text(
                "<!doctype html><title>Current React build</title>", encoding="utf-8"
            )
            with patch("app.BUILT_FRONTEND", build_dir):
                server = self._server()
                for path in ("/", "/argus", "/miniapp?preview=1"):
                    with urlopen(f"http://127.0.0.1:{server.server_port}{path}", timeout=2) as response:
                        body = response.read().decode("utf-8")

                    self.assertEqual(response.status, 200, path)
                    self.assertIn("Current React build", body, path)

    def test_miniapp_catalog_exposes_the_mock_product_concept(self):
        server = self._server()
        request = Request(
            f"http://127.0.0.1:{server.server_port}/api/miniapp/catalog",
            headers={"CF-Ray": "public-tunnel-test"},
        )

        with urlopen(request, timeout=2) as response:
            payload = json.loads(response.read().decode("utf-8"))

        self.assertEqual(response.status, 200)
        self.assertEqual(payload["api_contract_version"], 5)
        self.assertEqual(
            [product["id"] for product in payload["products"]],
            ["entropy-box", "career-module-candidate", "knowledge-module-candidate"],
        )
        self.assertTrue(all("price" not in product for product in payload["products"]))

    def test_disabled_telegram_token_is_not_reported_as_configured(self):
        server = self._server()
        request = Request(f"http://127.0.0.1:{server.server_port}/api/miniapp/catalog")

        with patch.dict("os.environ", {"TELEGRAM_BOT_TOKEN": " disabled "}):
            with urlopen(request, timeout=2) as response:
                payload = json.loads(response.read().decode("utf-8"))

        self.assertFalse(payload["telegram_configured"])

    def test_cloudflare_tunnel_cannot_read_private_workspace_state(self):
        server = self._server()
        request = Request(
            f"http://127.0.0.1:{server.server_port}/api/state",
            headers={"CF-Ray": "public-tunnel-test"},
        )

        with self.assertRaises(HTTPError) as response:
            urlopen(request, timeout=2)

        self.assertEqual(response.exception.code, 403)
        payload = json.loads(response.exception.read().decode("utf-8"))
        response.exception.close()
        self.assertNotIn("conversations", payload)

    def test_cloudflare_tunnel_cannot_read_database_health(self):
        server = self._server()
        request = Request(
            f"http://127.0.0.1:{server.server_port}/health",
            headers={"CF-Ray": "public-tunnel-test"},
        )

        with patch("app.DATABASE_ENGINE.connect") as connect:
            with self.assertRaises(HTTPError) as response:
                urlopen(request, timeout=2)

        self.assertEqual(response.exception.code, 403)
        payload = json.loads(response.exception.read().decode("utf-8"))
        response.exception.close()
        self.assertEqual(
            payload["error"],
            "Подробная проверка состояния доступна только локально.",
        )
        connect.assert_not_called()

    def test_untrusted_browser_origin_cannot_read_private_workspace_or_memory(self):
        server = self._server()
        paths = (
            "/api/state",
            "/api/memory?workspace=career",
            "/api/observability/events?utc_offset=360",
        )

        with (
            patch("app.STORE") as store,
            patch("app.project_context_sources") as project_context_sources,
        ):
            for path in paths:
                with self.subTest(path=path):
                    request = Request(
                        f"http://127.0.0.1:{server.server_port}{path}",
                        headers={"Origin": "https://untrusted.example"},
                    )
                    with self.assertRaises(HTTPError) as response:
                        urlopen(request, timeout=2)

                    self.assertEqual(response.exception.code, 403)
                    response.exception.close()

        store.list_conversations.assert_not_called()
        project_context_sources.assert_not_called()

    def test_local_browser_origin_can_read_private_workspace_state(self):
        server = self._server()
        request = Request(
            f"http://127.0.0.1:{server.server_port}/api/state",
            headers={"Origin": "http://127.0.0.1:5174"},
        )

        with patch("app.STORE") as store:
            store.list_conversations.return_value = []
            store.list_tasks.return_value = []
            store.list_recent_turns.return_value = [{
                "id": "queued-turn",
                "conversation_id": "queued-conversation",
                "request": "Prepare a response",
                "status": "thinking",
                "job_status": "queued",
                "queue_position": 2,
                "created_at": "2026-11-23T10:00:00+00:00",
                "updated_at": "2026-11-23T10:00:00+00:00",
                "task_id": None,
                "error": None,
            }]
            store.list_recent_messages.return_value = []
            with urlopen(request, timeout=2) as response:
                payload = json.loads(response.read().decode("utf-8"))
                api_contract_header = response.headers.get("X-Entropy-API-Contract")

        self.assertEqual(response.status, 200)
        self.assertEqual(api_contract_header, str(API_CONTRACT_VERSION))
        self.assertEqual(payload["conversations"], [])
        self.assertEqual(payload["api_contract_version"], 5)
        self.assertEqual(payload["turns"][0]["job_status"], "queued")
        self.assertEqual(payload["turns"][0]["queue_position"], 2)

    def test_cloudflare_tunnel_blocks_career_rag_and_event_reads(self):
        server = self._server()
        requests = (
            ("GET", "/api/career/applications", None),
            ("GET", "/api/career/applications/summary?as_of_date=2026-11-15", None),
            ("GET", "/api/memory?workspace=career", None),
            ("POST", "/api/memory/preferences", b'{"workspace":"general","source_id":"career-profile","enabled":true}'),
            ("POST", "/api/memory/content", b'{"source_id":"continuity-memory","content":"Changed","expected_revision":"' + b"0" * 64 + b'"}'),
            ("POST", "/api/rag/search", b'{"scope":"career","question":"test"}'),
            ("GET", "/api/chat/turns/00000000-0000-0000-0000-000000000001", None),
            ("GET", "/api/observability/events", None),
        )

        for method, path, body in requests:
            with self.subTest(method=method, path=path):
                headers = {"CF-Connecting-IP": "203.0.113.10"}
                if body is not None:
                    headers["Content-Type"] = "application/json"
                request = Request(
                    f"http://127.0.0.1:{server.server_port}{path}",
                    data=body,
                    headers=headers,
                    method=method,
                )

                with self.assertRaises(HTTPError) as response:
                    urlopen(request, timeout=2)

                self.assertEqual(response.exception.code, 403)
                self.assertEqual(
                    response.exception.headers.get(API_CONTRACT_HEADER),
                    str(API_CONTRACT_VERSION),
                )
                response.exception.close()

    def test_chat_turn_result_route_returns_only_the_requested_turn(self):
        turn_id = "00000000-0000-0000-0000-000000000001"
        result = {
            "id": turn_id,
            "conversation_id": "entropy-career-test",
            "status": "completed",
            "reply": "Краткий разбор вакансии.",
        }
        with patch("app.STORE") as store:
            store.get_chat_turn_result.return_value = result
            server = self._server()
            with urlopen(
                f"http://127.0.0.1:{server.server_port}/api/chat/turns/{turn_id}",
                timeout=2,
            ) as response:
                payload = json.loads(response.read().decode("utf-8"))

        self.assertEqual(
            payload,
            {
                "turn_id": turn_id,
                "conversation_id": "entropy-career-test",
                "status": "completed",
                "reply": "Краткий разбор вакансии.",
            },
        )
        store.get_chat_turn_result.assert_called_once_with(turn_id)

    def test_memory_context_is_reviewable_and_career_profile_is_opt_in_for_general(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "docs").mkdir()
            (root / "data").mkdir()
            (root / "AGENTS.md").write_text("Project rules", encoding="utf-8")
            (root / "docs" / "CHARTER.md").write_text("Project purpose", encoding="utf-8")
            (root / "docs" / "MVP.md").write_text("Product scope", encoding="utf-8")
            (root / "LEARNING.md").write_text("Current progress\n\n## Дорожная карта\nLong roadmap", encoding="utf-8")
            (root / "data" / "entropy_memory.md").write_text("Stable preference", encoding="utf-8")
            (root / "data" / "career_profile.md").write_text("Career-only profile", encoding="utf-8")

            with patch("app.ROOT", root), patch("app.STORE.list_memory_source_preferences", return_value={}):
                general_sources = project_context_sources("general")
                career_sources = project_context_sources("career")
                general_context = load_project_context("general")
                career_context = load_project_context("career")

            with patch("app.ROOT", root), patch("app.STORE.list_memory_source_preferences", return_value={"career-profile": True}):
                enabled_general_sources = project_context_sources("general", {"career-profile": True})
                enabled_general_context = load_project_context("general")

        general_ids = {source["id"] for source in general_sources}
        career_ids = {source["id"] for source in career_sources}
        self.assertIn("continuity-memory", general_ids)
        self.assertIn("career-profile", general_ids)
        self.assertIn("career-profile", career_ids)
        general_profile = next(source for source in general_sources if source["id"] == "career-profile")
        career_profile = next(source for source in career_sources if source["id"] == "career-profile")
        enabled_profile = next(source for source in enabled_general_sources if source["id"] == "career-profile")
        self.assertFalse(general_profile["selected"])
        self.assertFalse(general_profile["included"])
        self.assertTrue(general_profile["sensitive"])
        memory_source = next(
            source for source in general_sources if source["id"] == "continuity-memory"
        )
        self.assertTrue(memory_source["editable"])
        self.assertTrue(general_profile["editable"])
        self.assertEqual(len(general_profile["content_revision"]), 64)
        self.assertTrue(career_profile["selected"])
        self.assertTrue(career_profile["included"])
        self.assertTrue(enabled_profile["included"])
        self.assertIn("Stable preference", general_context)
        self.assertNotIn("Career-only profile", general_context)
        self.assertIn("Career-only profile", career_context)
        self.assertIn("Career-only profile", enabled_general_context)
        self.assertNotIn("Long roadmap", general_context)

    def test_configured_private_context_directory_is_used_instead_of_project_data(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "docs").mkdir()
            (root / "data").mkdir()
            (root / "AGENTS.md").write_text("Project rules", encoding="utf-8")
            (root / "docs" / "CHARTER.md").write_text("Project purpose", encoding="utf-8")
            (root / "docs" / "MVP.md").write_text("Product scope", encoding="utf-8")
            (root / "LEARNING.md").write_text("Current progress", encoding="utf-8")
            (root / "data" / "entropy_memory.md").write_text(
                "private memory sentinel", encoding="utf-8"
            )
            (root / "data" / "career_profile.md").write_text(
                "private career profile sentinel", encoding="utf-8"
            )
            preview_context = root / "preview-context"
            preview_context.mkdir()
            (preview_context / "entropy_memory.md").write_text(
                "synthetic preview memory", encoding="utf-8"
            )
            (preview_context / "career_profile.md").write_text(
                "synthetic preview profile", encoding="utf-8"
            )

            with (
                patch("app.ROOT", root),
                patch.dict(os.environ, {"ENTROPY_CONTEXT_DATA_DIR": str(preview_context)}),
                patch("app.STORE.list_memory_source_preferences", return_value={}),
            ):
                career_sources = project_context_sources("career")
                career_context = load_project_context("career")

        memory_source = next(source for source in career_sources if source["id"] == "continuity-memory")
        profile_source = next(source for source in career_sources if source["id"] == "career-profile")
        self.assertEqual(memory_source["content"], "synthetic preview memory")
        self.assertEqual(profile_source["content"], "synthetic preview profile")
        self.assertIn("synthetic preview memory", career_context)
        self.assertIn("synthetic preview profile", career_context)
        self.assertNotIn("private memory sentinel", career_context)
        self.assertNotIn("private career profile sentinel", career_context)

    def test_missing_private_context_directory_does_not_offer_unwritable_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            missing_context = root / "not-created"
            with (
                patch("app.ROOT", root),
                patch("app.private_context_root", return_value=missing_context),
            ):
                sources = project_context_sources("career")

        by_id = {source["id"]: source for source in sources}
        self.assertFalse(by_id["continuity-memory"]["available"])
        self.assertFalse(by_id["continuity-memory"]["editable"])
        self.assertFalse(by_id["career-profile"]["editable"])
        self.assertIsNone(by_id["career-profile"]["content_revision"])

    def test_oversized_private_context_is_bounded_and_read_only(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            context_root = root / "context"
            context_root.mkdir()
            (context_root / "career_profile.md").write_text(
                "x" * 20_000,
                encoding="utf-8",
            )
            with (
                patch("app.ROOT", root),
                patch("app.private_context_root", return_value=context_root),
            ):
                sources = project_context_sources("career")

        profile = next(source for source in sources if source["id"] == "career-profile")
        self.assertTrue(profile["available"])
        self.assertTrue(profile["truncated"])
        self.assertFalse(profile["editable"])
        self.assertIsNone(profile["content_revision"])
        self.assertLessEqual(len(profile["content"].encode("utf-8")), 12_000)

    def test_memory_api_uses_configured_private_context_directory(self):
        server = self._server()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            personal_data = root / "data"
            preview_context = root / "preview-context"
            personal_data.mkdir()
            preview_context.mkdir()
            (personal_data / "entropy_memory.md").write_text(
                "private memory sentinel", encoding="utf-8"
            )
            (personal_data / "career_profile.md").write_text(
                "private career profile sentinel", encoding="utf-8"
            )
            (preview_context / "entropy_memory.md").write_text(
                "synthetic preview memory", encoding="utf-8"
            )
            (preview_context / "career_profile.md").write_text(
                "synthetic preview profile", encoding="utf-8"
            )

            with (
                patch("app.ROOT", root),
                patch.dict(
                    os.environ,
                    {"ENTROPY_CONTEXT_DATA_DIR": str(preview_context)},
                ),
                patch("app.STORE.list_memory_source_preferences", return_value={}),
                patch("app.rag.configured", return_value=False),
                patch("app.rag.ready", return_value=False),
                patch("app.rag.authentication_configured", return_value=False),
            ):
                with urlopen(
                    f"http://127.0.0.1:{server.server_port}/api/memory?workspace=career",
                    timeout=2,
                ) as response:
                    payload = json.loads(response.read().decode("utf-8"))

        sources = {source["id"]: source for source in payload["sources"]}
        self.assertEqual(response.status, 200)
        self.assertEqual(
            sources["continuity-memory"]["content"], "synthetic preview memory"
        )
        self.assertEqual(
            sources["career-profile"]["content"], "synthetic preview profile"
        )
        response_text = json.dumps(payload, ensure_ascii=False)
        self.assertNotIn("private memory sentinel", response_text)
        self.assertNotIn("private career profile sentinel", response_text)

    def test_memory_content_api_saves_atomically_from_local_origin_and_detects_stale_edits(self):
        server = self._server()
        with tempfile.TemporaryDirectory() as directory:
            private_context = Path(directory)
            path = private_context / "entropy_memory.md"
            path.write_text("Old note", encoding="utf-8")
            old_revision = hashlib.sha256(b"Old note").hexdigest()
            payload = {
                "source_id": "continuity-memory",
                "content": "Updated note\n",
                "expected_revision": old_revision,
            }
            request = Request(
                f"http://127.0.0.1:{server.server_port}/api/memory/content",
                data=json.dumps(payload).encode("utf-8"),
                headers={
                    "Content-Type": "application/json",
                    "Origin": "http://127.0.0.1:5173",
                },
                method="POST",
            )
            with patch("app.private_context_root", return_value=private_context):
                with urlopen(request, timeout=2) as response:
                    saved = json.loads(response.read().decode("utf-8"))
                with self.assertRaises(HTTPError) as conflict:
                    urlopen(request, timeout=2)
                self.assertEqual(response.status, 200)
                self.assertEqual(path.read_text(encoding="utf-8"), "Updated note\n")
                self.assertEqual(saved["source_id"], "continuity-memory")
                self.assertEqual(
                    saved["content_revision"],
                    hashlib.sha256(b"Updated note\n").hexdigest(),
                )
                self.assertEqual(conflict.exception.code, 409)
                conflict.exception.close()

            request_without_origin = Request(
                f"http://127.0.0.1:{server.server_port}/api/memory/content",
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with self.assertRaises(HTTPError) as missing_origin:
                urlopen(request_without_origin, timeout=2)
            self.assertEqual(missing_origin.exception.code, 403)
            missing_origin.exception.close()

    def test_memory_endpoint_shows_sensitive_profile_disabled_in_general(self):
        server = self._server()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "data").mkdir()
            (root / "data" / "career_profile.md").write_text("Private test profile", encoding="utf-8")
            with (
                patch("app.ROOT", root),
                patch("app.STORE.list_memory_source_preferences", return_value={}),
                patch("app.rag.configured", return_value=False),
                patch("app.rag.ready", return_value=False),
                patch("app.rag.authentication_configured", return_value=False),
            ):
                with urlopen(f"http://127.0.0.1:{server.server_port}/api/memory?workspace=general", timeout=2) as response:
                    payload = json.loads(response.read().decode("utf-8"))

        profile = next(source for source in payload["sources"] if source["id"] == "career-profile")
        self.assertEqual(response.status, 200)
        self.assertFalse(profile["selected"])
        self.assertFalse(profile["included"])
        self.assertTrue(profile["sensitive"])

    def test_memory_endpoint_returns_local_sources_without_prompt_metadata(self):
        server = self._server()
        sources = [
            {
                "id": "career-profile",
                "title": "Карьерный профиль",
                "path": "data/career_profile.md",
                "purpose": "Career only",
                "content": "Local profile",
                "available": True,
                "included": True,
                "truncated": False,
                "modified_at": None,
                "included_in": ["career"],
                "prompt_heading": "internal heading",
            }
        ]
        with (
            patch("app.project_context_sources", return_value=sources),
            patch("app.STORE.list_memory_source_preferences", return_value={}),
            patch("app.rag.configured", return_value=True),
            patch.dict("os.environ", {"ENTROPY_RAG_WEBHOOK_TOKEN": "configured-token"}),
        ):
            with urlopen(f"http://127.0.0.1:{server.server_port}/api/memory?workspace=career", timeout=2) as response:
                payload = json.loads(response.read().decode("utf-8"))

        self.assertEqual(payload["workspace"], "career")
        self.assertEqual(payload["history_limit"], 12)
        self.assertEqual(payload["sources"][0]["content"], "Local profile")
        self.assertNotIn("prompt_heading", payload["sources"][0])
        dynamic = {source["id"]: source for source in payload["dynamic_sources"]}
        self.assertTrue(dynamic["career-rag"]["enabled"])
        self.assertTrue(dynamic["career-rag"]["endpoint_configured"])
        self.assertTrue(dynamic["career-rag"]["authentication_configured"])
        self.assertFalse(dynamic["career-rag"]["connection_verified"])
        self.assertEqual(dynamic["conversation-history"]["enabled"], True)
        self.assertIn("12 предыдущих сообщений", dynamic["conversation-history"]["description"])

    def test_memory_endpoint_distinguishes_rag_url_from_missing_token(self):
        server = self._server()
        with (
            patch("app.STORE.list_memory_source_preferences", return_value={}),
            patch("app.rag.configured", return_value=True),
            patch.dict("os.environ", {"ENTROPY_RAG_WEBHOOK_TOKEN": ""}),
        ):
            with urlopen(f"http://127.0.0.1:{server.server_port}/api/memory?workspace=career", timeout=2) as response:
                payload = json.loads(response.read().decode("utf-8"))

        career_rag = next(source for source in payload["dynamic_sources"] if source["id"] == "career-rag")
        self.assertTrue(career_rag["endpoint_configured"])
        self.assertFalse(career_rag["authentication_configured"])
        self.assertFalse(career_rag["enabled"])
        self.assertFalse(career_rag["connection_verified"])

    def test_rag_search_endpoint_does_not_send_request_with_disabled_token(self):
        server = self._server()
        request = Request(
            f"http://127.0.0.1:{server.server_port}/api/rag/search",
            data=json.dumps({"scope": "career", "question": "Покажи мой опыт"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )

        with (
            patch.dict(
                "os.environ",
                {
                    "ENTROPY_RAG_SEARCH_WEBHOOK_URL": "https://n8n.example/webhook",
                    "ENTROPY_RAG_WEBHOOK_TOKEN": " Disabled ",
                },
            ),
            patch("app.rag.open_without_redirects") as open_url,
            patch("app.STORE.add_observability_event") as add_event,
        ):
            with self.assertRaises(HTTPError) as response:
                urlopen(request, timeout=2)

        self.assertEqual(response.exception.code, 503)
        self.assertIn("ENTROPY_RAG_WEBHOOK_TOKEN", response.exception.read().decode("utf-8"))
        response.exception.close()
        open_url.assert_not_called()
        add_event.assert_called_once()
        self.assertEqual(add_event.call_args.args[2:4], ("rag.search.failed", "failed"))
        self.assertIn("область career", add_event.call_args.args[4])

    def test_rag_search_endpoint_records_successful_empty_results(self):
        server = self._server()
        request = Request(
            f"http://127.0.0.1:{server.server_port}/api/rag/search",
            data=json.dumps({"scope": "career", "question": "synthetic empty search"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )

        with (
            patch("app.rag.search", return_value={"ok": True, "scope": "career", "results": []}),
            patch("app.STORE.add_observability_event") as add_event,
            urlopen(request, timeout=2) as response,
        ):
            payload = json.loads(response.read().decode("utf-8"))

        self.assertEqual(response.status, 200)
        self.assertEqual(payload["results"], [])
        add_event.assert_called_once()
        self.assertEqual(add_event.call_args.args[2:4], ("rag.search.empty", "completed"))
        self.assertIn("область career", add_event.call_args.args[4])
        self.assertNotIn("synthetic empty search", add_event.call_args.args[4])

    def test_memory_endpoint_rejects_unknown_workspace(self):
        server = self._server()
        with self.assertRaises(HTTPError) as response:
            urlopen(f"http://127.0.0.1:{server.server_port}/api/memory?workspace=admin", timeout=2)

        self.assertEqual(response.exception.code, 400)
        response.exception.close()

    def test_tracker_source_is_career_only_and_off_by_default(self):
        server = self._server()
        snapshot = {"actions": [], "follow_ups": [], "more_actions": False, "more_follow_ups": False}
        with (
            patch("app.STORE.list_memory_source_preferences", return_value={}),
            patch("app.STORE.career_tracker_context_snapshot", return_value=snapshot) as read_tracker,
        ):
            for workspace in ("general", "career"):
                with urlopen(f"http://127.0.0.1:{server.server_port}/api/memory?workspace={workspace}", timeout=2) as response:
                    payload = json.load(response)
                source = next((item for item in payload["sources"] if item["id"] == "career-tracker"), None)
                if workspace == "general":
                    self.assertIsNone(source)
                    read_tracker.assert_not_called()
                else:
                    self.assertIsNotNone(source)
                    self.assertFalse(source["selected"])
                    self.assertFalse(source["included"])
                    self.assertFalse(source["editable"])
                    self.assertTrue(source["sensitive"])
                    self.assertNotIn("prompt_heading", source)

    def test_tracker_preference_cannot_enable_the_source_in_general_chat(self):
        server = self._server()
        request = Request(
            f"http://127.0.0.1:{server.server_port}/api/memory/preferences",
            data=b'{"workspace":"general","source_id":"career-tracker","enabled":true}',
            headers={"Content-Type": "application/json", "Origin": "http://127.0.0.1:5174"},
            method="POST",
        )
        with patch("app.STORE.set_memory_source_preference") as save_preference:
            with self.assertRaises(HTTPError) as response:
                urlopen(request, timeout=2)
            self.assertEqual(response.exception.code, 400)
            response.exception.close()
            save_preference.assert_not_called()

    def test_tracker_preference_endpoint_accepts_explicit_career_selection(self):
        server = self._server()
        request = Request(
            f"http://127.0.0.1:{server.server_port}/api/memory/preferences",
            data=b'{"workspace":"career","source_id":"career-tracker","enabled":true}',
            headers={"Content-Type": "application/json", "Origin": "http://127.0.0.1:5174"},
            method="POST",
        )
        with (
            patch("app.STORE.career_tracker_context_snapshot", return_value={"actions": [], "follow_ups": []}),
            patch("app.STORE.list_memory_source_preferences", return_value={"career-tracker": True}),
            patch("app.STORE.set_memory_source_preference") as save_preference,
        ):
            with urlopen(request, timeout=2) as response:
                payload = json.load(response)
        self.assertEqual(payload, {"source_id": "career-tracker", "selected": True, "included": True})
        save_preference.assert_called_once_with("career", "career-tracker", True)

    def test_unavailable_tracker_source_can_still_be_disabled(self):
        server = self._server()
        preferences = {"career-tracker": True}
        request = Request(
            f"http://127.0.0.1:{server.server_port}/api/memory/preferences",
            data=b'{"workspace":"career","source_id":"career-tracker","enabled":false}',
            headers={"Content-Type": "application/json", "Origin": "http://127.0.0.1:5174"},
            method="POST",
        )

        def save(_workspace, source_id, enabled):
            preferences[source_id] = enabled

        with (
            patch("app.STORE.career_tracker_context_snapshot", side_effect=OperationalError("", {}, RuntimeError("private detail"))),
            patch("app.STORE.list_memory_source_preferences", side_effect=lambda _workspace: dict(preferences)),
            patch("app.STORE.set_memory_source_preference", side_effect=save),
        ):
            with urlopen(request, timeout=2) as response:
                payload = json.load(response)
        self.assertEqual(payload, {"source_id": "career-tracker", "selected": False, "included": False})

    def test_memory_preference_endpoint_persists_an_explicit_selection(self):
        server = self._server()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "data").mkdir()
            (root / "data" / "career_profile.md").write_text("Private test profile", encoding="utf-8")
            request = Request(
                f"http://127.0.0.1:{server.server_port}/api/memory/preferences",
                data=json.dumps({"workspace": "general", "source_id": "career-profile", "enabled": True}).encode("utf-8"),
                headers={"Content-Type": "application/json", "Origin": "http://127.0.0.1:5174"},
                method="POST",
            )
            with (
                patch("app.ROOT", root),
                patch("app.STORE.set_memory_source_preference") as save_preference,
                patch("app.STORE.list_memory_source_preferences", return_value={"career-profile": True}),
            ):
                with urlopen(request, timeout=2) as response:
                    payload = json.loads(response.read().decode("utf-8"))

        self.assertEqual(response.status, 200)
        self.assertEqual(payload, {"source_id": "career-profile", "selected": True, "included": True})
        save_preference.assert_called_once_with("general", "career-profile", True)

    def test_memory_preference_endpoint_rejects_remote_browser_origin(self):
        server = self._server()
        request = Request(
            f"http://127.0.0.1:{server.server_port}/api/memory/preferences",
            data=b'{"workspace":"general","source_id":"career-profile","enabled":true}',
            headers={"Content-Type": "application/json", "Origin": "https://attacker.example"},
            method="POST",
        )
        with patch("app.STORE.set_memory_source_preference") as save_preference:
            with self.assertRaises(HTTPError) as response:
                urlopen(request, timeout=2)

        self.assertEqual(response.exception.code, 403)
        response.exception.close()
        save_preference.assert_not_called()

    def test_memory_preference_endpoint_rejects_invalid_values_and_missing_files(self):
        server = self._server()
        bad_payloads = (
            {"workspace": "general", "source_id": "career-profile", "enabled": 1},
            {"workspace": "admin", "source_id": "career-profile", "enabled": True},
            {"workspace": [], "source_id": "career-profile", "enabled": True},
            {"workspace": "general", "source_id": "unknown", "enabled": True},
        )
        for payload in bad_payloads:
            with self.subTest(payload=payload):
                request = Request(
                    f"http://127.0.0.1:{server.server_port}/api/memory/preferences",
                    data=json.dumps(payload).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with self.assertRaises(HTTPError) as response:
                    urlopen(request, timeout=2)
                self.assertEqual(response.exception.code, 400)
                response.exception.close()

        with tempfile.TemporaryDirectory() as directory:
            request = Request(
                f"http://127.0.0.1:{server.server_port}/api/memory/preferences",
                data=json.dumps({"workspace": "general", "source_id": "career-profile", "enabled": True}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with patch("app.ROOT", Path(directory)), patch("app.STORE.set_memory_source_preference") as save_preference:
                with self.assertRaises(HTTPError) as response:
                    urlopen(request, timeout=2)
        self.assertEqual(response.exception.code, 400)
        response.exception.close()
        save_preference.assert_not_called()

    def test_health_returns_generic_unavailable_when_database_is_down(self):
        server = self._server()

        with patch(
            "app.DATABASE_ENGINE.connect",
            side_effect=OperationalError("SELECT 1", {}, RuntimeError("private details")),
        ):
            with self.assertRaises(HTTPError) as response:
                urlopen(f"http://127.0.0.1:{server.server_port}/health", timeout=2)

        self.assertEqual(response.exception.code, 503)
        payload = json.loads(response.exception.read().decode("utf-8"))
        response.exception.close()
        self.assertEqual(payload, {"status": "unavailable", "database": "unavailable"})
        self.assertNotIn("private details", repr(payload))

    def test_utc_day_start_uses_browser_local_midnight(self):
        current = datetime(2026, 11, 9, 19, 0, tzinfo=timezone.utc)

        self.assertEqual(
            _utc_day_start(360, current),
            "2026-11-09T18:00:00+00:00",
        )

    def test_utc_day_start_rejects_out_of_range_offset(self):
        with self.assertRaises(ValueError):
            _utc_day_start(900)

    def test_observability_rejects_invalid_browser_offset(self):
        server = self._server()

        with self.assertRaises(HTTPError) as response:
            urlopen(
                f"http://127.0.0.1:{server.server_port}/api/observability/events?utc_offset=900",
                timeout=2,
            )

        self.assertEqual(response.exception.code, 400)
        response.exception.close()

    def test_observability_uses_browser_local_day_boundary(self):
        server = self._server()
        since = _utc_day_start(360)
        summary = {
            "events_today": 1,
            "orders_today": 1,
            "failed_today": 0,
            "completed_workflows_today": 0,
            "active_workflows": 0,
            "active_agents": 0,
            "active_agent_events": [
                {
                    "id": 42,
                    "correlation_id": "active-branch",
                    "source": "veltrics",
                    "event_type": "task.started",
                    "status": "running",
                    "detail": "A task is running.",
                    "created_at": "2026-11-09T19:00:00+00:00",
                }
            ],
            "latest_component_events": [
                {
                    "id": 42,
                    "correlation_id": "active-branch",
                    "source": "veltrics",
                    "event_type": "task.started",
                    "status": "running",
                    "detail": "A task is running.",
                    "created_at": "2026-11-09T19:00:00+00:00",
                }
            ],
        }

        with (
            patch("app.STORE") as store,
            patch("app.AGENTS") as agents,
            patch("app.rag.ready", return_value=True),
            patch("app.n8n.configured", return_value=True),
            patch("app.n8n.event_token_configured", return_value=False),
            patch("app.telegram_token_configured", return_value=True),
        ):
            agents.mode = "local-demo"
            store.list_observability_events.return_value = []
            store.observability_summary.return_value = summary
            with urlopen(
                f"http://127.0.0.1:{server.server_port}/api/observability/events?utc_offset=360",
                timeout=2,
            ) as response:
                payload = json.loads(response.read().decode("utf-8"))

        self.assertEqual(payload["summary"], summary)
        self.assertEqual(payload["api_contract_version"], 5)
        self.assertEqual(payload["runtime_mode"], "local-demo")
        self.assertTrue(payload["rag_configured"])
        self.assertTrue(payload["n8n_configured"])
        self.assertFalse(payload["n8n_event_token_configured"])
        self.assertTrue(payload["telegram_configured"])
        store.observability_summary.assert_called_once_with(since)

    def test_state_returns_service_unavailable_when_database_is_down(self):
        server = self._server()

        with patch("app.STORE", UnavailableStore()):
            with self.assertRaises(HTTPError) as response:
                urlopen(f"http://127.0.0.1:{server.server_port}/api/state", timeout=2)

        self.assertEqual(response.exception.code, 503)
        payload = json.loads(response.exception.read().decode("utf-8"))
        response.exception.close()
        self.assertIn("База данных Entropy недоступна", payload["error"])
        self.assertNotIn("database details", payload["error"])

    def test_conversation_history_returns_safe_service_unavailable_when_database_is_down(self):
        server = self._server()

        with patch("app.STORE", UnavailableStore()):
            with self.assertRaises(HTTPError) as response:
                urlopen(
                    f"http://127.0.0.1:{server.server_port}/api/conversations/conversation-1",
                    timeout=2,
                )

        self.assertEqual(response.exception.code, 503)
        payload = json.loads(response.exception.read().decode("utf-8"))
        response.exception.close()
        self.assertIn("История диалога недоступна", payload["error"])
        self.assertNotIn("database details", payload["error"])

    def test_conversation_history_loads_ids_outside_the_recent_list(self):
        server = self._server()
        with patch("app.STORE", RecentListIndependentConversationStore()):
            with urlopen(
                f"http://127.0.0.1:{server.server_port}/api/conversations/older-conversation",
                timeout=2,
            ) as response:
                payload = json.loads(response.read().decode("utf-8"))

        self.assertEqual(response.status, 200)
        self.assertEqual(
            payload,
            {
                "conversation": {
                    "id": "older-conversation",
                    "title": "Old saved chat",
                    "created_at": "2000-01-01T00:00:00+00:00",
                    "updated_at": "2000-01-01T00:00:00+00:00",
                },
                "messages": [{"speaker": "Kars", "body": "History for older-conversation"}],
            },
        )

    def test_conversation_history_page_returns_workspace_scoped_cursor(self):
        server = self._server()
        with patch("app.STORE", ConversationHistoryStore()):
            with urlopen(
                f"http://127.0.0.1:{server.server_port}/api/conversations/history?workspace=career",
                timeout=2,
            ) as response:
                payload = json.loads(response.read().decode("utf-8"))

        self.assertEqual(response.status, 200)
        self.assertEqual(payload["conversations"][0]["id"], "entropy-career-older")
        self.assertTrue(payload["has_more"])
        self.assertEqual(
            payload["next_cursor"],
            {"updated_at": "2026-11-02T00:00:00+00:00", "id": "entropy-career-older"},
        )

    def test_conversation_history_rejects_invalid_cursors_before_database_access(self):
        server = self._server()
        invalid_queries = (
            "workspace=unknown",
            "workspace=general&before_updated_at=2026-11-01T00%3A00%3A00%2B00%3A00",
            f"workspace=general&before_updated_at={'x' * 65}&before_id=chat-1",
            "workspace=general&before_updated_at=not-a-date&before_id=chat-1",
            f"workspace=general&before_updated_at=2026-11-01T00%3A00%3A00%2B00%3A00&before_id={'x' * 101}",
        )

        with patch("app.STORE") as store:
            for query in invalid_queries:
                with self.subTest(query=query[:70]):
                    with self.assertRaises(HTTPError) as response:
                        urlopen(
                            f"http://127.0.0.1:{server.server_port}/api/conversations/history?{query}",
                            timeout=2,
                        )
                    self.assertEqual(response.exception.code, 400)
                    response.exception.close()

        store.list_conversation_page.assert_not_called()

    def test_task_state_returns_safe_service_unavailable_when_database_is_down(self):
        server = self._server()

        with patch("app.STORE", UnavailableTaskStore()):
            with self.assertRaises(HTTPError) as response:
                urlopen(f"http://127.0.0.1:{server.server_port}/api/tasks/task-1", timeout=2)

        self.assertEqual(response.exception.code, 503)
        payload = json.loads(response.exception.read().decode("utf-8"))
        response.exception.close()
        self.assertIn("Состояние задачи недоступно", payload["error"])
        self.assertNotIn("database details", payload["error"])

    def test_task_state_exposes_semantic_event_types_to_the_workspace(self):
        server = self._server()
        event = {
            "id": 7,
            "task_id": "task-1",
            "actor": "Entropy",
            "detail": "План сформирован.",
            "event_type": "task.plan.ready",
            "created_at": "2026-11-23T10:00:00+00:00",
        }

        with patch("app.STORE") as store:
            store.get_task.return_value = {"id": "task-1", "status": "planning"}
            store.list_events.return_value = [event]
            with urlopen(f"http://127.0.0.1:{server.server_port}/api/tasks/task-1", timeout=2) as response:
                payload = json.loads(response.read().decode("utf-8"))

        self.assertEqual(payload["events"][0]["event_type"], "task.plan.ready")

    def test_chat_rejects_non_object_json_without_worker_crash(self):
        server = self._server()
        request = Request(f"http://127.0.0.1:{server.server_port}/api/chat", data=b"[]", method="POST")
        with self.assertRaises(HTTPError) as response:
            urlopen(request, timeout=2)
        self.assertEqual(response.exception.code, 400)
        payload = json.loads(response.exception.read().decode("utf-8"))
        response.exception.close()
        self.assertIn("JSON-объектом", payload["error"])

    def test_chat_rejects_non_text_message_before_store_access(self):
        server = self._server()
        request = Request(
            f"http://127.0.0.1:{server.server_port}/api/chat",
            data=json.dumps({"message": ["Проверь эти требования"]}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )

        with patch("app.STORE") as store, patch("app.WORKERS") as workers:
            with self.assertRaises(HTTPError) as response:
                urlopen(request, timeout=2)

        self.assertEqual(response.exception.code, 400)
        payload = json.loads(response.exception.read().decode("utf-8"))
        response.exception.close()
        self.assertIn("должно быть текстом", payload["error"])
        store.get_task.assert_not_called()
        store.create_chat_turn.assert_not_called()
        workers.submit.assert_not_called()

    def test_chat_rejects_non_string_workspace_and_conversation_id(self):
        server = self._server()
        invalid_cases = (
            (
                {"message": "Разбери вакансию", "workspace": []},
                "рабочая вкладка",
            ),
            (
                {"message": "Помоги с задачей", "conversation_id": []},
                "идентификатор диалога",
            ),
        )

        with (
            patch("app.STORE") as store,
            patch("app.WORKERS") as workers,
            patch("app.AGENTS", SimpleNamespace(
                entropy_output_tokens=1200,
                veltrics_output_tokens=800,
                psyche_output_tokens=600,
            )),
            patch("app._claim_chat_turn") as claim,
        ):
            for payload, expected_error in invalid_cases:
                with self.subTest(field=expected_error):
                    request = Request(
                        f"http://127.0.0.1:{server.server_port}/api/chat",
                        data=json.dumps(payload).encode("utf-8"),
                        headers={"Content-Type": "application/json"},
                        method="POST",
                    )
                    with self.assertRaises(HTTPError) as response:
                        urlopen(request, timeout=2)

                    self.assertEqual(response.exception.code, 400)
                    response_payload = json.loads(
                        response.exception.read().decode("utf-8")
                    )
                    response.exception.close()
                    self.assertIn(expected_error, response_payload["error"])

        store.get_task.assert_not_called()
        store.create_chat_turn.assert_not_called()
        workers.submit.assert_not_called()
        claim.assert_not_called()

    def test_chat_rejects_invalid_request_id_before_store_access(self):
        server = self._server()
        request = Request(
            f"http://127.0.0.1:{server.server_port}/api/chat",
            data=json.dumps({
                "message": "Проверь повторную отправку",
                "request_id": "not-a-uuid",
            }).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )

        with (
            patch("app.STORE") as store,
            patch("app.WORKERS") as workers,
        ):
            with self.assertRaises(HTTPError) as response:
                urlopen(request, timeout=2)

        self.assertEqual(response.exception.code, 400)
        payload = json.loads(response.exception.read().decode("utf-8"))
        response.exception.close()
        self.assertIn("UUID", payload["error"])
        store.get_chat_turn_by_request_id.assert_not_called()
        store.create_chat_turn.assert_not_called()
        workers.submit.assert_not_called()

    def test_chat_rejects_invalid_timezone_before_store_access_or_admission(self):
        server = self._server()
        with (
            patch("app.STORE") as store,
            patch("app.WORKERS") as workers,
            patch("app._claim_chat_turn") as claim,
        ):
            for offset in (True, "-300", 841, -841, 1.5):
                with self.subTest(offset=offset):
                    request = Request(
                        f"http://127.0.0.1:{server.server_port}/api/chat",
                        data=json.dumps({
                            "message": "Что делать дальше?",
                            "request_id": "11111111-1111-4111-8111-111111111111",
                            "timezone_offset_minutes": offset,
                        }).encode("utf-8"),
                        headers={"Content-Type": "application/json"},
                        method="POST",
                    )
                    with self.assertRaises(HTTPError) as response:
                        urlopen(request, timeout=2)
                    self.assertEqual(response.exception.code, 400)
                    response.exception.close()
        store.get_chat_turn_by_request_id.assert_not_called()
        store.create_chat_turn.assert_not_called()
        workers.submit.assert_not_called()
        claim.assert_not_called()

    def test_chat_returns_service_unavailable_when_follow_up_lookup_fails(self):
        server = self._server()
        request = Request(
            f"http://127.0.0.1:{server.server_port}/api/chat",
            data=json.dumps({
                "message": "Продолжи задачу",
                "conversation_id": "conversation-1",
                "follow_up_task_id": "task-1",
            }).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )

        with (
            patch("app.STORE") as store,
            patch("app.WORKERS") as workers,
            patch("app.AGENTS", SimpleNamespace(
                entropy_output_tokens=1200,
                veltrics_output_tokens=800,
                psyche_output_tokens=600,
            )),
            patch("app._claim_chat_turn") as claim,
        ):
            store.get_task.side_effect = OperationalError(
                "SELECT",
                {},
                RuntimeError("database unavailable"),
            )
            with self.assertRaises(HTTPError) as response:
                urlopen(request, timeout=2)

        self.assertEqual(response.exception.code, 503)
        payload = json.loads(response.exception.read().decode("utf-8"))
        response.exception.close()
        self.assertIn("проверить задачу", payload["error"])
        store.create_chat_turn.assert_not_called()
        workers.submit.assert_not_called()
        claim.assert_not_called()

    def test_chat_retry_returns_saved_turn_without_resubmitting_worker(self):
        server = self._server()
        capacity = threading.BoundedSemaphore(1)
        active_conversations = set()
        request_id = "11111111-1111-4111-8111-111111111111"
        turns_by_request_id = {}
        future = Future()

        def create_turn(
            turn_id,
            conversation_id,
            request_text,
            title,
            task_id=None,
            client_request_id=None,
            job_payload=None,
        ):
            del title
            turns_by_request_id[client_request_id] = {
                "id": turn_id,
                "conversation_id": conversation_id,
                "request": request_text,
                "task_id": task_id,
                "job_payload": job_payload,
            }
            return turn_id

        request_body = json.dumps({
            "message": "Проверь повторную отправку",
            "request_id": request_id,
            "timezone_offset_minutes": -300,
        }).encode("utf-8")

        def submit_request():
            request = Request(
                f"http://127.0.0.1:{server.server_port}/api/chat",
                data=request_body,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urlopen(request, timeout=2) as response:
                return response.status, json.loads(response.read().decode("utf-8"))

        with (
            patch("app.TURN_CAPACITY", capacity),
            patch("app.ACTIVE_CONVERSATION_TURNS", active_conversations),
            patch("app.STORE") as store,
            patch("app.WORKERS") as workers,
            patch("app.AGENTS", SimpleNamespace(
                entropy_output_tokens=1200,
                veltrics_output_tokens=800,
                psyche_output_tokens=600,
            )),
        ):
            store.get_chat_turn_by_request_id.side_effect = turns_by_request_id.get
            store.create_chat_turn.side_effect = create_turn
            workers.submit.return_value = future

            first_status, first_payload = submit_request()
            second_status, second_payload = submit_request()

            self.assertEqual(first_status, 202)
            self.assertEqual(second_status, 202)
            self.assertEqual(second_payload, first_payload)
            self.assertTrue(first_payload["conversation_id"])
            self.assertTrue(first_payload["turn_id"])
            store.create_chat_turn.assert_called_once()
            workers.submit.assert_called_once()
            self.assertEqual(workers.submit.call_args.args[-1], -300)
            self.assertEqual(turns_by_request_id[request_id]["job_payload"]["version"], 2)
            self.assertEqual(
                turns_by_request_id[request_id]["job_payload"]["timezone_offset_minutes"], -300,
            )
            self.assertEqual(
                turns_by_request_id[request_id]["job_payload"]["workspace"],
                "general",
            )
            self.assertEqual(
                turns_by_request_id[request_id]["job_payload"]["output_token_limits"],
                {"entropy": 1200, "veltrics": 800, "psyche": 600},
            )

            future.set_result(None)

        self.assertEqual(active_conversations, set())

    def test_concurrent_chat_retry_rechecks_request_id_after_admission_conflict(self):
        server = self._server()
        request_id = "33333333-3333-4333-8333-333333333333"
        conversation_id = "chat-idempotency-race"
        request_text = "Сохрани ответ только один раз"
        request_identity = {
            "workspace": "general",
            "output_token_limits": {"entropy": 1200, "veltrics": 800, "psyche": 600},
            "follow_up_task_id": None,
        }
        existing_turn = {
            "id": "accepted-turn-id",
            "conversation_id": conversation_id,
            "request": request_text,
            "task_id": None,
            "job_payload": request_identity,
        }
        request = Request(
            f"http://127.0.0.1:{server.server_port}/api/chat",
            data=json.dumps({
                "message": request_text,
                "conversation_id": conversation_id,
                "request_id": request_id,
            }).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )

        with (
            patch("app.STORE") as store,
            patch("app.AGENTS", SimpleNamespace(
                entropy_output_tokens=1200,
                veltrics_output_tokens=800,
                psyche_output_tokens=600,
            )),
            patch("app.WORKERS") as workers,
            patch("app._claim_chat_turn", return_value="conversation_busy"),
        ):
            store.get_chat_turn_by_request_id.side_effect = [None, existing_turn]
            with urlopen(request, timeout=2) as response:
                payload = json.loads(response.read().decode("utf-8"))

        self.assertEqual(response.status, 202)
        self.assertEqual(
            payload,
            {"conversation_id": conversation_id, "turn_id": "accepted-turn-id"},
        )
        self.assertEqual(store.get_chat_turn_by_request_id.call_count, 2)
        store.create_chat_turn.assert_not_called()
        workers.submit.assert_not_called()

    def test_chat_retry_rejects_same_id_with_different_output_settings(self):
        server = self._server()
        request_id = "22222222-2222-4222-8222-222222222222"
        request = Request(
            f"http://127.0.0.1:{server.server_port}/api/chat",
            data=json.dumps({
                "message": "Same request",
                "conversation_id": "settings-chat",
                "workspace": "general",
                "request_id": request_id,
                "output_token_limits": {"entropy": 1200, "veltrics": 800, "psyche": 600},
            }).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        store_job_payload = {
            "version": 1,
            "workspace": "general",
            "output_token_limits": {"entropy": 900, "veltrics": 800, "psyche": 600},
            "follow_up_task_id": None,
            "runtime": {"model": "test-model"},
        }

        with (
            patch("app.STORE") as store,
            patch("app.WORKERS") as workers,
            patch("app.AGENTS", SimpleNamespace(
                entropy_output_tokens=1200,
                veltrics_output_tokens=800,
                psyche_output_tokens=600,
            )),
        ):
            store.get_chat_turn_by_request_id.return_value = {
                "id": "saved-turn",
                "conversation_id": "settings-chat",
                "request": "Same request",
                "task_id": None,
                "job_payload": store_job_payload,
            }

            with self.assertRaises(HTTPError) as response:
                urlopen(request, timeout=2)

        self.assertEqual(response.exception.code, 409)
        payload = json.loads(response.exception.read().decode("utf-8"))
        response.exception.close()
        self.assertIn("уже использован", payload["error"])
        store.create_chat_turn.assert_not_called()
        workers.submit.assert_not_called()

    def test_startup_resubmits_only_queued_chat_jobs_with_matching_runtime(self):
        runtime = {
            "mode": "openai-live",
            "entropy_model": "gpt-6.1-sol",
            "veltrics_model": "gpt-6.1-sol",
            "reasoning_effort": "medium",
        }
        job_payload = {
            "version": 1,
            "workspace": "career",
            "output_token_limits": {"entropy": 900, "veltrics": 700, "psyche": 500},
            "follow_up_task_id": None,
            "runtime": runtime,
        }
        queued_job = {
            "turn_id": "resume-turn",
            "payload": json.dumps(job_payload),
            "conversation_id": "resume-conversation",
            "request": "Разбери вакансию.",
        }
        future = Future()

        with (
            patch("app.STORE") as store,
            patch("app.WORKERS") as workers,
            patch("app.AGENTS", SimpleNamespace(
                mode="openai-live",
                model="gpt-6.1-sol",
                veltrics_model="gpt-6.1-sol",
                reasoning_effort="medium",
                entropy_output_tokens=1200,
                veltrics_output_tokens=800,
                psyche_output_tokens=600,
            )),
            patch("app._claim_chat_turn", return_value=None) as claim,
            patch("app._release_chat_turn") as release,
        ):
            store.list_queued_chat_turn_jobs.return_value = [queued_job]
            workers.submit.return_value = future

            dispatched = _dispatch_queued_chat_turn_jobs()

            self.assertEqual(dispatched, 1)
            claim.assert_called_once_with("resume-conversation")
            workers.submit.assert_called_once_with(
                run_turn,
                "resume-turn",
                "resume-conversation",
                "Разбери вакансию.",
                "career",
                900,
                700,
                500,
                None,
            )
            store.interrupt_queued_chat_turn_job.assert_not_called()

            future.set_result(None)

        release.assert_called_once_with("resume-conversation")

    def test_startup_does_not_resume_chat_job_after_runtime_change(self):
        old_runtime = {
            "mode": "openai-live",
            "entropy_model": "gpt-6.1-sol",
            "veltrics_model": "gpt-6.1-sol",
            "reasoning_effort": "low",
        }
        queued_job = {
            "turn_id": "changed-runtime-turn",
            "payload": json.dumps({
                "version": 1,
                "workspace": "general",
                "output_token_limits": {"entropy": 900, "veltrics": 700, "psyche": 500},
                "follow_up_task_id": None,
                "runtime": old_runtime,
            }),
            "conversation_id": "changed-runtime-conversation",
            "request": "Old request",
        }

        with (
            patch("app.STORE") as store,
            patch("app.WORKERS") as workers,
            patch("app.AGENTS", SimpleNamespace(
                mode="openai-live",
                model="gpt-6.1-sol",
                veltrics_model="gpt-6.1-sol",
                reasoning_effort="high",
            )),
            patch("app._claim_chat_turn") as claim,
        ):
            store.list_queued_chat_turn_jobs.return_value = [queued_job]

            dispatched = _dispatch_queued_chat_turn_jobs()

        self.assertEqual(dispatched, 0)
        store.interrupt_queued_chat_turn_job.assert_called_once_with(
            "changed-runtime-turn",
            "RuntimeConfigurationChanged",
        )
        claim.assert_not_called()
        workers.submit.assert_not_called()

    def test_startup_resumes_v2_timezone_jobs_and_refuses_invalid_versions(self):
        runtime = {
            "mode": "demo", "entropy_model": None,
            "veltrics_model": None, "reasoning_effort": None,
        }
        base_payload = {
            "version": 2,
            "workspace": "career",
            "output_token_limits": {"entropy": 900, "veltrics": 700, "psyche": 500},
            "follow_up_task_id": None,
            "runtime": runtime,
            "timezone_offset_minutes": -300,
        }
        cases = (
            ("browser-timezone", base_payload, True),
            ("legacy-fallback", {**base_payload, "timezone_offset_minutes": None}, True),
            ("invalid-bool", {**base_payload, "timezone_offset_minutes": True}, False),
            ("invalid-range", {**base_payload, "timezone_offset_minutes": -841}, False),
            ("unexpected-v1-field", {**base_payload, "version": 1}, False),
            ("unknown-version", {**base_payload, "version": 3}, False),
            ("missing-v2-field", {
                key: value for key, value in base_payload.items() if key != "timezone_offset_minutes"
            }, False),
        )
        for name, payload, valid in cases:
            with (
                self.subTest(case=name),
                patch("app.STORE") as store,
                patch("app.WORKERS") as workers,
                patch("app.AGENTS", SimpleNamespace(
                    mode="demo", entropy_output_tokens=1200,
                    veltrics_output_tokens=800, psyche_output_tokens=600,
                )),
                patch("app._claim_chat_turn", return_value=None) as claim,
                patch("app._release_chat_turn"),
            ):
                store.list_queued_chat_turn_jobs.return_value = [{
                    "turn_id": "timezone-job", "payload": json.dumps(payload),
                    "conversation_id": "timezone-chat", "request": "Next action",
                }]
                workers.submit.return_value = Future()
                self.assertEqual(_dispatch_queued_chat_turn_jobs(), int(valid))
                if valid:
                    workers.submit.assert_called_once_with(
                        run_turn, "timezone-job", "timezone-chat", "Next action", "career",
                        900, 700, 500, None, payload["timezone_offset_minutes"],
                    )
                    store.interrupt_queued_chat_turn_job.assert_not_called()
                else:
                    store.interrupt_queued_chat_turn_job.assert_called_once_with(
                        "timezone-job", "InvalidPersistedChatJob",
                    )
                    claim.assert_not_called()
                    workers.submit.assert_not_called()

    def test_startup_leaves_queued_chat_jobs_waiting_when_capacity_is_full(self):
        queued_job = {
            "turn_id": "waiting-turn",
            "payload": json.dumps({
                "version": 1,
                "workspace": "general",
                "output_token_limits": {"entropy": 900, "veltrics": 700, "psyche": 500},
                "follow_up_task_id": None,
                "runtime": {
                    "mode": "local-demo",
                    "entropy_model": "demo",
                    "veltrics_model": "demo",
                    "reasoning_effort": None,
                },
            }),
            "conversation_id": "waiting-conversation",
            "request": "Wait until capacity is free",
        }

        with (
            patch("app.STORE") as store,
            patch("app.WORKERS") as workers,
            patch("app.AGENTS", SimpleNamespace(
                mode="local-demo",
                model="demo",
                veltrics_model="demo",
                entropy_output_tokens=1200,
                veltrics_output_tokens=800,
                psyche_output_tokens=600,
            )),
            patch("app._claim_chat_turn", return_value="capacity_full") as claim,
        ):
            store.list_queued_chat_turn_jobs.return_value = [queued_job]

            dispatched = _dispatch_queued_chat_turn_jobs()

        self.assertEqual(dispatched, 0)
        claim.assert_called_once_with("waiting-conversation")
        workers.submit.assert_not_called()
        store.interrupt_queued_chat_turn_job.assert_not_called()

    def test_chat_rejects_overload_before_persisting_messages_or_turns(self):
        server = self._server()
        capacity = threading.BoundedSemaphore(1)
        self.assertTrue(capacity.acquire(blocking=False))
        request = Request(
            f"http://127.0.0.1:{server.server_port}/api/chat",
            data=json.dumps({"message": "Подготовь предложение"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )

        with (
            patch("app.TURN_CAPACITY", capacity),
            patch("app.ACTIVE_CONVERSATION_TURNS", set()),
            patch("app.STORE") as store,
            patch("app.WORKERS") as workers,
            patch("app.AGENTS", SimpleNamespace(
                entropy_output_tokens=1200,
                veltrics_output_tokens=800,
                psyche_output_tokens=600,
            )),
        ):
            with self.assertRaises(HTTPError) as response:
                urlopen(request, timeout=2)

        self.assertEqual(response.exception.code, 429)
        payload = json.loads(response.exception.read().decode("utf-8"))
        response.exception.close()
        self.assertIn("Очередь Entropy занята", payload["error"])
        store.ensure_conversation.assert_not_called()
        store.add_message.assert_not_called()
        store.create_turn.assert_not_called()
        workers.submit.assert_not_called()

    def test_chat_rejects_another_turn_for_an_active_conversation(self):
        server = self._server()
        capacity = threading.BoundedSemaphore(1)
        active_conversations = {"conversation-1"}
        request = Request(
            f"http://127.0.0.1:{server.server_port}/api/chat",
            data=json.dumps({
                "message": "Второй запрос",
                "conversation_id": "conversation-1",
            }).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )

        with (
            patch("app.TURN_CAPACITY", capacity),
            patch("app.ACTIVE_CONVERSATION_TURNS", active_conversations),
            patch("app.STORE") as store,
            patch("app.WORKERS") as workers,
            patch("app.AGENTS", SimpleNamespace(
                entropy_output_tokens=1200,
                veltrics_output_tokens=800,
                psyche_output_tokens=600,
            )),
        ):
            with self.assertRaises(HTTPError) as response:
                urlopen(request, timeout=2)

        self.assertEqual(response.exception.code, 409)
        payload = json.loads(response.exception.read().decode("utf-8"))
        response.exception.close()
        self.assertIn("уже обрабатывается", payload["error"])
        self.assertEqual(active_conversations, {"conversation-1"})
        self.assertTrue(capacity.acquire(blocking=False))
        capacity.release()
        store.create_chat_turn.assert_not_called()
        store.add_message.assert_not_called()
        workers.submit.assert_not_called()

    def test_chat_returns_saved_false_when_chat_turn_storage_fails(self):
        server = self._server()
        capacity = threading.BoundedSemaphore(1)
        active_conversations = set()
        request = Request(
            f"http://127.0.0.1:{server.server_port}/api/chat",
            data=json.dumps({
                "message": "Сохрани этот черновик",
                "conversation_id": "conversation-1",
            }).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )

        with (
            patch("app.TURN_CAPACITY", capacity),
            patch("app.ACTIVE_CONVERSATION_TURNS", active_conversations),
            patch("app.STORE") as store,
            patch("app.WORKERS") as workers,
            patch("app.AGENTS", SimpleNamespace(
                entropy_output_tokens=1200,
                veltrics_output_tokens=800,
                psyche_output_tokens=600,
            )),
        ):
            store.create_chat_turn.side_effect = OperationalError(
                "INSERT",
                {},
                RuntimeError("database unavailable"),
            )
            with self.assertRaises(HTTPError) as response:
                urlopen(request, timeout=2)

        self.assertEqual(response.exception.code, 503)
        payload = json.loads(response.exception.read().decode("utf-8"))
        response.exception.close()
        self.assertFalse(payload["request_saved"])
        self.assertEqual(active_conversations, set())
        self.assertTrue(capacity.acquire(blocking=False))
        capacity.release()
        workers.submit.assert_not_called()

    def test_chat_marks_persisted_turn_failed_when_executor_is_unavailable(self):
        server = self._server()
        capacity = threading.BoundedSemaphore(1)
        active_conversations = set()
        request = Request(
            f"http://127.0.0.1:{server.server_port}/api/chat",
            data=json.dumps({
                "message": "Запусти обработку",
                "conversation_id": "conversation-1",
            }).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )

        with (
            patch("app.TURN_CAPACITY", capacity),
            patch("app.ACTIVE_CONVERSATION_TURNS", active_conversations),
            patch("app.STORE") as store,
            patch("app.WORKERS") as workers,
            patch("app.AGENTS", SimpleNamespace(
                entropy_output_tokens=1200,
                veltrics_output_tokens=800,
                psyche_output_tokens=600,
            )),
        ):
            workers.submit.side_effect = RuntimeError("executor unavailable")
            store.fail_chat_turn_before_start.return_value = True
            with self.assertRaises(HTTPError) as response:
                urlopen(request, timeout=2)

        self.assertEqual(response.exception.code, 503)
        payload = json.loads(response.exception.read().decode("utf-8"))
        response.exception.close()
        self.assertTrue(payload["request_saved"])
        self.assertTrue(payload["turn_failed"])
        self.assertEqual(payload["conversation_id"], "conversation-1")
        store.create_chat_turn.assert_called_once()
        store.fail_chat_turn_before_start.assert_called_once()
        turn_id = store.create_chat_turn.call_args.args[0]
        event_args, event_kwargs = store.add_observability_event.call_args
        self.assertEqual(
            event_args,
            (
                turn_id,
                "entropy",
                "chat.turn.failed",
                "failed",
                "Обработчик фоновых задач не смог начать обработку сообщения.",
            ),
        )
        self.assertEqual(
            event_kwargs,
            {"idempotency_key": f"chat.turn.failed:{turn_id}"},
        )
        self.assertEqual(active_conversations, set())
        self.assertTrue(capacity.acquire(blocking=False))
        capacity.release()

    def test_chat_admission_is_atomic_for_concurrent_requests_to_same_conversation(self):
        capacity = threading.BoundedSemaphore(8)
        active_conversations = set()
        start = threading.Barrier(8)
        outcomes = []
        thread_errors = []

        def claim_turn():
            try:
                start.wait(timeout=3)
                outcomes.append(_claim_chat_turn("shared-conversation"))
            except Exception as error:
                thread_errors.append(error)

        with (
            patch("app.TURN_CAPACITY", capacity),
            patch("app.ACTIVE_CONVERSATION_TURNS", active_conversations),
        ):
            threads = [threading.Thread(target=claim_turn) for _ in range(8)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=4)

            self.assertFalse(any(thread.is_alive() for thread in threads))
            self.assertEqual(thread_errors, [])
            self.assertEqual(outcomes.count(None), 1)
            self.assertEqual(outcomes.count("conversation_busy"), 7)
            self.assertEqual(active_conversations, {"shared-conversation"})

            _release_chat_turn("shared-conversation")
            self.assertEqual(active_conversations, set())
            permits = [capacity.acquire(blocking=False) for _ in range(8)]
            self.assertTrue(all(permits))
            for _ in permits:
                capacity.release()

    def test_chat_worker_slot_is_released_after_the_turn_finishes(self):
        server = self._server()
        capacity = threading.BoundedSemaphore(1)
        active_conversations = set()
        future = Future()
        request = Request(
            f"http://127.0.0.1:{server.server_port}/api/chat",
            data=json.dumps({
                "message": "Подготовь предложение",
                "conversation_id": "conversation-1",
            }).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )

        with (
            patch("app.TURN_CAPACITY", capacity),
            patch("app.ACTIVE_CONVERSATION_TURNS", active_conversations),
            patch("app.STORE") as store,
            patch("app.WORKERS") as workers,
            patch("app.AGENTS", SimpleNamespace(
                entropy_output_tokens=1200,
                veltrics_output_tokens=800,
                psyche_output_tokens=600,
            )),
        ):
            workers.submit.return_value = future
            with urlopen(request, timeout=2) as response:
                payload = json.loads(response.read().decode("utf-8"))
            self.assertEqual(response.status, 202)
            self.assertFalse(capacity.acquire(blocking=False))
            self.assertIn("conversation-1", active_conversations)
            future.set_result(None)
            self.assertTrue(capacity.acquire(blocking=False))
            capacity.release()
            self.assertTrue(payload["turn_id"])
            store.create_chat_turn.assert_called_once()
            self.assertNotIn("conversation-1", active_conversations)

    def test_chat_rejects_negative_content_length(self):
        server = self._server()
        connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=2)
        self.addCleanup(connection.close)
        connection.request(
            "POST",
            "/api/chat",
            body=None,
            headers={"Content-Length": "-1", "Content-Type": "application/json"},
        )
        response = connection.getresponse()
        self.assertEqual(response.status, 400)
        self.assertIn("прочитать запрос", json.loads(response.read().decode("utf-8"))["error"])

    def test_chat_rejects_ambiguous_http_body_framing(self):
        server = self._server()
        requests = (
            (
                "chunked request body",
                b"Transfer-Encoding: chunked\r\n",
                b"2\r\n{}\r\n0\r\n\r\n",
            ),
            (
                "empty transfer encoding header",
                b"Transfer-Encoding: \r\n",
                b"{}",
            ),
            (
                "duplicate content lengths",
                b"Content-Length: 2\r\nContent-Length: 0\r\n",
                b"{}",
            ),
        )

        for description, body_headers, body in requests:
            with self.subTest(description=description):
                request = (
                    b"POST /api/chat HTTP/1.1\r\n"
                    b"Host: localhost\r\n"
                    b"Content-Type: application/json\r\n"
                    + body_headers
                    + b"Connection: close\r\n\r\n"
                    + body
                )
                with socket.create_connection(
                    ("127.0.0.1", server.server_port), timeout=2
                ) as client:
                    client.sendall(request)
                    client.shutdown(socket.SHUT_WR)
                    response = bytearray()
                    while chunk := client.recv(4096):
                        response.extend(chunk)

                status_line = bytes(response).split(b"\r\n", maxsplit=1)[0]
                self.assertIn(b"400", status_line)
                payload = json.loads(bytes(response).split(b"\r\n\r\n", maxsplit=1)[1])
                self.assertEqual(payload["error"], "Не удалось прочитать запрос.")

    def test_chat_rejects_oversized_content_length(self):
        server = self._server()
        connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=2)
        self.addCleanup(connection.close)
        connection.request(
            "POST",
            "/api/chat",
            body=None,
            headers={"Content-Length": "64001", "Content-Type": "application/json"},
        )
        response = connection.getresponse()
        self.assertEqual(response.status, 413)
        response.read()

    def test_local_preview_order_works_when_telegram_token_is_configured(self):
        server = self._server()
        store = OrderStore()
        request = Request(
            f"http://127.0.0.1:{server.server_port}/api/miniapp/orders",
            data=json.dumps({"product_id": "entropy-box", "init_data": ""}).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Origin": "http://127.0.0.1:5186",
            },
            method="POST",
        )

        with (
            patch.dict("os.environ", {
                "TELEGRAM_BOT_TOKEN": "configured-bot-token",
                "ENTROPY_MINIAPP_PREVIEW": "1",
                "ENTROPY_LOCAL_FRONTEND_PORT": "5186",
            }),
            patch("app.STORE", store),
            patch("app.n8n.configured", return_value=False),
        ):
            with urlopen(request, timeout=2) as response:
                payload = json.loads(response.read().decode("utf-8"))

        self.assertEqual(response.status, 201)
        self.assertEqual(payload["order"]["source"], "miniapp_preview")
        self.assertEqual(payload["workflow"]["status"], "not_configured")
        self.assertEqual(len(store.events), 1)

    def test_retried_miniapp_order_returns_saved_order_without_redispatch(self):
        server = self._server()
        store = OrderStore()
        request_id = "11111111-1111-4111-8111-111111111111"

        def submit_order():
            request = Request(
                f"http://127.0.0.1:{server.server_port}/api/miniapp/orders",
                data=json.dumps({
                    "product_id": "entropy-box",
                    "init_data": "",
                    "request_id": request_id,
                }).encode("utf-8"),
                headers={
                    "Content-Type": "application/json",
                    "Origin": "http://127.0.0.1:5174",
                },
                method="POST",
            )
            with urlopen(request, timeout=2) as response:
                return response.status, json.loads(response.read().decode("utf-8"))

        with (
            patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": "configured-bot-token", "ENTROPY_MINIAPP_PREVIEW": "1"}),
            patch("app.STORE", store),
            patch("app.n8n.configured", return_value=True),
            patch("app.n8n.dispatch_order", return_value=(True, "accepted", 200)) as dispatch_order,
        ):
            first_status, first = submit_order()
            replay_status, replay = submit_order()

        self.assertEqual(first_status, 201)
        self.assertEqual(replay_status, 200)
        self.assertFalse(first["replayed"])
        self.assertTrue(replay["replayed"])
        self.assertEqual(replay["order"]["id"], first["order"]["id"])
        self.assertEqual(replay["workflow"]["status"], "duplicate")
        dispatch_order.assert_not_called()
        self.assertEqual(first["workflow"]["status"], "queued")
        self.assertEqual(len(store.events), 1)

    def test_invalid_miniapp_order_request_id_is_rejected_before_storage(self):
        server = self._server()
        store = OrderStore()
        request = Request(
            f"http://127.0.0.1:{server.server_port}/api/miniapp/orders",
            data=json.dumps({
                "product_id": "entropy-box",
                "init_data": "",
                "request_id": "not-a-uuid",
            }).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Origin": "http://127.0.0.1:5174",
            },
            method="POST",
        )

        with (
            patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": "configured-bot-token", "ENTROPY_MINIAPP_PREVIEW": "1"}),
            patch("app.STORE", store),
        ):
            with self.assertRaises(HTTPError) as response:
                urlopen(request, timeout=2)

        self.assertEqual(response.exception.code, 400)
        response.exception.close()
        self.assertEqual(store.create_calls, 0)
        self.assertEqual(store.events, [])

    def test_miniapp_request_id_reuse_for_another_product_returns_conflict(self):
        server = self._server()
        store = OrderStore()
        request_id = "11111111-1111-4111-8111-111111111111"

        def submit_order(product_id):
            request = Request(
                f"http://127.0.0.1:{server.server_port}/api/miniapp/orders",
                data=json.dumps({
                    "product_id": product_id,
                    "init_data": "",
                    "request_id": request_id,
                }).encode("utf-8"),
                headers={
                    "Content-Type": "application/json",
                    "Origin": "http://127.0.0.1:5174",
                },
                method="POST",
            )
            return urlopen(request, timeout=2)

        with (
            patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": "configured-bot-token", "ENTROPY_MINIAPP_PREVIEW": "1"}),
            patch("app.STORE", store),
            patch("app.n8n.configured", return_value=False),
        ):
            with submit_order("entropy-box") as response:
                self.assertEqual(response.status, 201)
            with self.assertRaises(HTTPError) as conflict:
                submit_order("career-module-candidate")

        self.assertEqual(conflict.exception.code, 409)
        conflict.exception.close()
        self.assertEqual(store.create_calls, 2)
        self.assertEqual(len(store.events), 1)

    def test_cloudflare_tunnel_cannot_use_local_preview_order_origin(self):
        server = self._server()
        store = OrderStore()
        request = Request(
            f"http://127.0.0.1:{server.server_port}/api/miniapp/orders",
            data=json.dumps({"product_id": "entropy-box", "init_data": ""}).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Origin": "http://127.0.0.1:5174",
                "CF-Ray": "public-tunnel-test",
            },
            method="POST",
        )

        with (
            patch.dict("os.environ", {"TELEGRAM_BOT_TOKEN": "", "ENTROPY_MINIAPP_PREVIEW": "1"}),
            patch("app.STORE", store),
        ):
            with self.assertRaises(HTTPError) as response:
                urlopen(request, timeout=2)

        self.assertEqual(response.exception.code, 503)
        response.exception.close()
        self.assertEqual(store.events, [])

    def test_cloudflare_miniapp_order_accepts_verified_telegram_launch(self):
        server = self._server()
        store = OrderStore()
        request = Request(
            f"http://127.0.0.1:{server.server_port}/api/miniapp/orders",
            data=json.dumps({"product_id": "entropy-box", "init_data": "signed-init-data"}).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Origin": "https://entropy.example",
                "CF-Ray": "public-tunnel-test",
            },
            method="POST",
        )

        with (
            patch.dict("os.environ", {"TELEGRAM_BOT_TOKEN": "configured-bot-token", "ENTROPY_MINIAPP_PREVIEW": "1"}),
            patch("app.telegram_user_id", return_value=1234) as validate_init_data,
            patch("app.STORE", store),
            patch("app.n8n.configured", return_value=False),
        ):
            with urlopen(request, timeout=2) as response:
                payload = json.loads(response.read().decode("utf-8"))

        self.assertEqual(response.status, 201)
        self.assertEqual(payload["order"]["source"], "telegram_miniapp")
        validate_init_data.assert_called_once_with("signed-init-data", "configured-bot-token")

    def test_disabled_telegram_token_cannot_validate_public_miniapp_order(self):
        server = self._server()
        store = OrderStore()
        request = Request(
            f"http://127.0.0.1:{server.server_port}/api/miniapp/orders",
            data=json.dumps({"product_id": "entropy-box", "init_data": "signed-with-disabled"}).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Origin": "https://entropy.example",
                "CF-Ray": "public-tunnel-test",
            },
            method="POST",
        )

        with (
            patch.dict("os.environ", {"TELEGRAM_BOT_TOKEN": "disabled", "ENTROPY_MINIAPP_PREVIEW": "0"}),
            patch("app.telegram_user_id") as validate_init_data,
            patch("app.STORE", store),
            patch("app.n8n.configured", return_value=False),
            patch.object(store, "create_order", wraps=store.create_order) as create_order,
        ):
            with self.assertRaises(HTTPError) as response:
                urlopen(request, timeout=2)

        self.assertEqual(response.exception.code, 503)
        response.exception.close()
        validate_init_data.assert_not_called()
        create_order.assert_not_called()
        self.assertEqual(store.events, [])

    def test_signed_n8n_callback_remains_available_through_cloudflare(self):
        server = self._server()
        payload = {
            "correlation_id": "order-1",
            "source": "n8n",
            "event_type": "workflow.started",
            "status": "running",
            "detail": "started",
        }
        request = Request(
            f"http://127.0.0.1:{server.server_port}/api/observability/events",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "X-Entropy-Event-Token": "event-secret",
                "CF-Ray": "public-tunnel-test",
            },
            method="POST",
        )

        with (
            patch.dict("os.environ", {"ENTROPY_N8N_EVENT_TOKEN": "event-secret"}),
            patch("app.STORE") as store,
        ):
            store.get_order.return_value = {"id": "order-1"}
            with urlopen(request, timeout=2) as response:
                result = json.loads(response.read().decode("utf-8"))

        self.assertEqual(response.status, 201)
        self.assertEqual(result, {"accepted": True})
        store.add_observability_event.assert_called_once()

    def test_workspace_agent_events_use_a_separate_local_token_and_metadata_contract(self):
        server = self._server()
        token = "workspace-agent-test-token-0123456789"
        correlation_id = "a" * 32
        event_type = "workspace_agent.task.started"
        event_id = hashlib.sha256(
            f"{correlation_id}\0{event_type}".encode("ascii")
        ).hexdigest()
        payload = {
            "correlation_id": correlation_id,
            "event_id": event_id,
            "event_type": event_type,
            "command": "task",
        }
        request = Request(
            f"http://127.0.0.1:{server.server_port}/api/workspace-agent/events",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "X-Entropy-Workspace-Agent-Token": token,
            },
            method="POST",
        )

        with (
            patch.dict(os.environ, {"ENTROPY_WORKSPACE_AGENT_EVENT_TOKEN": token}),
            patch("app.STORE") as store,
        ):
            store.add_observability_event.return_value = True
            with urlopen(request, timeout=2) as response:
                result = json.loads(response.read().decode("utf-8"))

        self.assertEqual(response.status, 201)
        self.assertEqual(result, {"accepted": True})
        store.add_observability_event.assert_called_once_with(
            correlation_id,
            "workspace_agent",
            event_type,
            "running",
            "Задача · Локальная задача запущена.",
            idempotency_key=f"workspace_agent:{event_id}",
        )

    def test_host_agent_reporter_reaches_the_private_argus_endpoint_end_to_end(self):
        server = self._server()
        token = "workspace-agent-end-to-end-token-0123456789"
        reporter = WorkspaceAgentEventReporter(
            f"http://127.0.0.1:{server.server_port}{EVENT_PATH}", token, timeout=1
        )

        with (
            patch.dict(os.environ, {"ENTROPY_WORKSPACE_AGENT_EVENT_TOKEN": token}),
            patch("app.STORE") as store,
        ):
            store.add_observability_event.return_value = True
            delivered = reporter(
                "c" * 32, "workspace_agent.proposal.applied", "edit"
            )

        self.assertTrue(delivered)
        store.add_observability_event.assert_called_once_with(
            "c" * 32,
            "workspace_agent",
            "workspace_agent.proposal.applied",
            "completed",
            "Правка файла · Проверенный diff записан в файл.",
            idempotency_key=(
                "workspace_agent:"
                + hashlib.sha256(
                    f"{'c' * 32}\0workspace_agent.proposal.applied".encode("ascii")
                ).hexdigest()
            ),
        )

    def test_workspace_agent_events_reject_wrong_token_and_cloudflare_requests(self):
        server = self._server()
        token = "workspace-agent-test-token-0123456789"
        payload = {
            "correlation_id": "a" * 32,
            "event_id": "b" * 64,
            "event_type": "workspace_agent.task.started",
            "command": "task",
        }

        def request(headers):
            return Request(
                f"http://127.0.0.1:{server.server_port}/api/workspace-agent/events",
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json", **headers},
                method="POST",
            )

        with (
            patch.dict(os.environ, {"ENTROPY_WORKSPACE_AGENT_EVENT_TOKEN": token}),
            patch("app.STORE") as store,
        ):
            with self.assertRaises(HTTPError) as invalid:
                urlopen(
                    request({"X-Entropy-Workspace-Agent-Token": "wrong-token"}),
                    timeout=2,
                )
            with self.assertRaises(HTTPError) as forwarded:
                urlopen(
                    request({
                        "X-Entropy-Workspace-Agent-Token": token,
                        "CF-Ray": "public-tunnel-test",
                    }),
                    timeout=2,
                )

        self.assertEqual(invalid.exception.code, 401)
        self.assertEqual(forwarded.exception.code, 403)
        invalid.exception.close()
        forwarded.exception.close()
        store.add_observability_event.assert_not_called()

    def test_workspace_agent_does_not_accept_the_n8n_callback_token(self):
        server = self._server()
        token = "n" * 40
        request = Request(
            f"http://127.0.0.1:{server.server_port}/api/workspace-agent/events",
            data=json.dumps({
                "correlation_id": "a" * 32,
                "event_id": "b" * 64,
                "event_type": "workspace_agent.task.started",
                "command": "task",
            }).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "X-Entropy-Workspace-Agent-Token": token,
            },
            method="POST",
        )
        with (
            patch.dict(
                os.environ,
                {
                    "ENTROPY_N8N_EVENT_TOKEN": token,
                    "ENTROPY_WORKSPACE_AGENT_EVENT_TOKEN": token,
                },
            ),
            patch("app.STORE") as store,
        ):
            with self.assertRaises(HTTPError) as response:
                urlopen(request, timeout=2)

        self.assertEqual(response.exception.code, 503)
        response.exception.close()
        store.add_observability_event.assert_not_called()

    def test_workspace_agent_events_reject_prompt_fields_and_deduplicate(self):
        server = self._server()
        token = "workspace-agent-test-token-0123456789"
        payload = {
            "correlation_id": "a" * 32,
            "event_id": "b" * 64,
            "event_type": "workspace_agent.proposal.prepared",
            "command": "edit",
            "detail": "raw prompt must never be accepted",
        }
        request = Request(
            f"http://127.0.0.1:{server.server_port}/api/workspace-agent/events",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "X-Entropy-Workspace-Agent-Token": token,
            },
            method="POST",
        )
        with (
            patch.dict(os.environ, {"ENTROPY_WORKSPACE_AGENT_EVENT_TOKEN": token}),
            patch("app.STORE") as store,
        ):
            with self.assertRaises(HTTPError) as invalid:
                urlopen(request, timeout=2)
            self.assertEqual(invalid.exception.code, 400)
            invalid.exception.close()

            payload.pop("detail")
            payload["event_id"] = "b" * 64
            request = Request(
                request.full_url,
                data=json.dumps(payload).encode("utf-8"),
                headers={
                    "Content-Type": "application/json",
                    "X-Entropy-Workspace-Agent-Token": token,
                },
                method="POST",
            )
            with self.assertRaises(HTTPError) as invalid_id:
                urlopen(request, timeout=2)
            self.assertEqual(invalid_id.exception.code, 400)
            invalid_id.exception.close()

            payload["event_id"] = hashlib.sha256(
                f"{payload['correlation_id']}\0{payload['event_type']}".encode("ascii")
            ).hexdigest()
            request = Request(
                request.full_url,
                data=json.dumps(payload).encode("utf-8"),
                headers={
                    "Content-Type": "application/json",
                    "X-Entropy-Workspace-Agent-Token": token,
                },
                method="POST",
            )
            store.add_observability_event.return_value = False
            with urlopen(request, timeout=2) as response:
                result = json.loads(response.read().decode("utf-8"))

        self.assertEqual(response.status, 200)
        self.assertEqual(result, {"accepted": True, "duplicate": True})

    def test_duplicate_n8n_callback_returns_success_without_replaying_state_change(self):
        server = self._server()
        payload = {
            "correlation_id": "order-1",
            "source": "n8n",
            "event_type": "workflow.started",
            "status": "running",
            "detail": "started",
            "event_id": "execution-42:workflow.started",
        }

        def post_callback():
            request = Request(
                f"http://127.0.0.1:{server.server_port}/api/observability/events",
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json", "X-Entropy-Event-Token": "event-secret"},
                method="POST",
            )
            with urlopen(request, timeout=2) as response:
                return response.status, json.loads(response.read().decode("utf-8"))

        with (
            patch.dict("os.environ", {"ENTROPY_N8N_EVENT_TOKEN": "event-secret"}),
            patch("app.STORE") as store,
        ):
            store.get_order.return_value = {"id": "order-1"}
            store.add_observability_event.side_effect = [True, False]
            first = post_callback()
            duplicate = post_callback()

        self.assertEqual(first, (201, {"accepted": True}))
        self.assertEqual(duplicate, (200, {"accepted": True, "duplicate": True}))
        self.assertEqual(store.add_observability_event.call_count, 2)
        self.assertEqual(
            store.add_observability_event.call_args.kwargs["idempotency_key"],
            "n8n:execution-42:workflow.started",
        )

    def test_n8n_callback_rejects_malformed_event_id(self):
        server = self._server()
        request = Request(
            f"http://127.0.0.1:{server.server_port}/api/observability/events",
            data=json.dumps({
                "correlation_id": "order-1",
                "source": "n8n",
                "event_type": "workflow.started",
                "status": "running",
                "detail": "started",
                "event_id": "bad id\nforged",
            }).encode("utf-8"),
            headers={"Content-Type": "application/json", "X-Entropy-Event-Token": "event-secret"},
            method="POST",
        )

        with (
            patch.dict("os.environ", {"ENTROPY_N8N_EVENT_TOKEN": "event-secret"}),
            patch("app.STORE") as store,
        ):
            with self.assertRaises(HTTPError) as response:
                urlopen(request, timeout=2)

        self.assertEqual(response.exception.code, 400)
        self.assertEqual(
            json.loads(response.exception.read().decode("utf-8")),
            {"error": "Событие не соответствует контракту."},
        )
        response.exception.close()
        store.get_order.assert_not_called()

    def test_disabled_n8n_callback_token_is_not_accepted_as_a_credential(self):
        server = self._server()
        request = Request(
            f"http://127.0.0.1:{server.server_port}/api/observability/events",
            data=json.dumps({
                "correlation_id": "order-1",
                "source": "n8n",
                "event_type": "workflow.started",
                "status": "running",
                "detail": "started",
            }).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "X-Entropy-Event-Token": "disabled",
            },
            method="POST",
        )

        with (
            patch.dict("os.environ", {"ENTROPY_N8N_EVENT_TOKEN": "disabled"}),
            patch("app.STORE") as store,
        ):
            with self.assertRaises(HTTPError) as response:
                urlopen(request, timeout=2)

        self.assertEqual(response.exception.code, 503)
        self.assertEqual(json.loads(response.exception.read().decode("utf-8")), {"error": "Приём событий n8n не настроен."})
        response.exception.close()
        store.get_order.assert_not_called()

    def test_n8n_callback_returns_401_for_non_ascii_invalid_token(self):
        server = self._server()
        request = Request(
            f"http://127.0.0.1:{server.server_port}/api/observability/events",
            data=json.dumps({"event_type": "workflow.started"}).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "X-Entropy-Event-Token": "wrong-é-token",
            },
            method="POST",
        )

        with (
            patch.dict("os.environ", {"ENTROPY_N8N_EVENT_TOKEN": "event-secret"}),
            patch("app.STORE") as store,
        ):
            with self.assertRaises(HTTPError) as response:
                urlopen(request, timeout=2)

        self.assertEqual(response.exception.code, 401)
        self.assertEqual(
            json.loads(response.exception.read().decode("utf-8")),
            {"error": "Недействительный токен события."},
        )
        response.exception.close()
        store.get_order.assert_not_called()

    def test_local_preview_accepts_only_the_loopback_video_preview_origin(self):
        handler = object.__new__(EntropyHandler)
        handler.client_address = ("127.0.0.1", 12345)
        with patch.dict("os.environ", {"ENTROPY_MINIAPP_PREVIEW": "1", "ENTROPY_PORT": "8767"}):
            handler.headers = {"Origin": "http://127.0.0.1:8767"}
            self.assertTrue(handler._is_local_preview_request())

        with patch.dict("os.environ", {"ENTROPY_MINIAPP_PREVIEW": "1", "ENTROPY_PORT": "8770"}):
            handler.headers = {"Origin": "http://127.0.0.1:8770"}
            self.assertTrue(handler._is_local_preview_request())
            handler.headers = {"Origin": "http://127.0.0.1:8768"}
            self.assertFalse(handler._is_local_preview_request())

        handler.client_address = ("192.0.2.10", 12345)
        handler.headers = {"Origin": "http://127.0.0.1:8767"}
        self.assertFalse(handler._is_local_preview_request())

    def test_local_preview_accepts_configured_compose_frontend_port(self):
        handler = object.__new__(EntropyHandler)
        handler.client_address = ("127.0.0.1", 12345)
        handler.headers = {"Origin": "http://127.0.0.1:5186"}

        with patch.dict("os.environ", {
            "ENTROPY_MINIAPP_PREVIEW": "1",
            "ENTROPY_LOCAL_FRONTEND_PORT": "5186",
        }):
            self.assertTrue(handler._is_local_preview_request())

        with patch.dict("os.environ", {
            "ENTROPY_MINIAPP_PREVIEW": "1",
            "ENTROPY_LOCAL_FRONTEND_PORT": "70000",
        }):
            self.assertFalse(handler._is_local_preview_request())

    def test_saved_order_is_queued_for_n8n_without_blocking_the_request(self):
        server = self._server()
        store = OrderStore()
        request = Request(
            f"http://127.0.0.1:{server.server_port}/api/miniapp/orders",
            data=json.dumps({"product_id": "entropy-box", "init_data": ""}).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Origin": "http://127.0.0.1:5174",
            },
            method="POST",
        )

        with (
            patch.dict("os.environ", {"TELEGRAM_BOT_TOKEN": "configured-bot-token", "ENTROPY_MINIAPP_PREVIEW": "1"}),
            patch("app.STORE", store),
            patch("app.n8n.configured", return_value=True),
            patch("app.n8n.dispatch_order", return_value=(True, "accepted", 200)) as dispatch_order,
        ):
            with urlopen(request, timeout=2) as response:
                payload = json.loads(response.read().decode("utf-8"))

        self.assertEqual(payload["workflow"]["status"], "queued")
        self.assertEqual(payload["workflow"]["message"], "Заказ сохранён; передача в n8n поставлена в очередь.")
        self.assertEqual(store.events[0][0][2], "workflow.dispatch_queued")
        self.assertEqual(store.events[0][0][3], "waiting")
        dispatch_order.assert_not_called()

    def test_saved_order_does_not_fail_when_n8n_delivery_is_deferred(self):
        server = self._server()
        store = OrderStore()
        request = Request(
            f"http://127.0.0.1:{server.server_port}/api/miniapp/orders",
            data=json.dumps({"product_id": "entropy-box", "init_data": ""}).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Origin": "http://127.0.0.1:5174",
            },
            method="POST",
        )

        with (
            patch.dict("os.environ", {"TELEGRAM_BOT_TOKEN": "configured-bot-token", "ENTROPY_MINIAPP_PREVIEW": "1"}),
            patch("app.STORE", store),
            patch("app.n8n.configured", return_value=True),
            patch("app.n8n.dispatch_order", return_value=(False, "rejected", 500)) as dispatch_order,
        ):
            with urlopen(request, timeout=2) as response:
                payload = json.loads(response.read().decode("utf-8"))

        self.assertEqual(response.status, 201)
        self.assertEqual(payload["order"]["source"], "miniapp_preview")
        self.assertIsNone(payload["workflow"]["http_status"])
        self.assertEqual(payload["workflow"]["status"], "queued")
        self.assertNotIn("HTTP 500", payload["workflow"]["message"])
        dispatch_order.assert_not_called()


class AuthHttpTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = temporary_test_directory("auth-http-")
        database_path = copy_migrated_database(self.temp_dir.name, "users.db")
        self.engine = create_database_engine(f"sqlite:///{database_path.as_posix()}")
        self.auth = AuthService(self.engine)
        self.auth.create_user("paint-user", "a sufficiently long passphrase", ["angel_paint"])
        self.env_patcher = patch.dict(os.environ, {
            "ENTROPY_AUTH_ENABLED": "1",
            "ENTROPY_AUTH_COOKIE_SECURE": "1",
        })
        self.auth_patcher = patch("app.AUTH", self.auth)
        self.auth_limiter_patcher = patch("app.AUTH_LOGIN_LIMITER", LoginAttemptLimiter())
        self.env_patcher.start()
        self.auth_patcher.start()
        self.auth_limiter_patcher.start()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), EntropyHandler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.server.server_port}"
        os.environ["ENTROPY_LOCAL_FRONTEND_PORT"] = str(self.server.server_port)

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.auth_limiter_patcher.stop()
        self.auth_patcher.stop()
        self.env_patcher.stop()
        self.engine.dispose()
        self.temp_dir.cleanup()

    def _request(
        self,
        method: str,
        path: str,
        *,
        payload=None,
        cookie: str | None = None,
        origin: str | None = None,
        host_header: str | None = None,
        forwarded_proto: str | None = None,
    ):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=3)
        body = json.dumps(payload).encode("utf-8") if payload is not None else None
        headers = {}
        if body is not None:
            headers["Content-Type"] = "application/json"
        if cookie:
            headers["Cookie"] = cookie
        if origin is not None:
            headers["Origin"] = origin
        if host_header is not None:
            headers["Host"] = host_header
        if forwarded_proto is not None:
            headers["X-Forwarded-Proto"] = forwarded_proto
        connection.request(method, path, body=body, headers=headers)
        response = connection.getresponse()
        raw = response.read()
        result = (response.status, json.loads(raw) if raw and response.headers.get_content_type() == "application/json" else raw, response.headers)
        connection.close()
        return result

    def test_account_login_cookie_module_gate_and_logout(self):
        status, payload, _ = self._request("GET", "/api/auth/session")
        self.assertEqual(status, 200)
        self.assertTrue(payload["auth_enabled"])
        self.assertFalse(payload["authenticated"])

        status, _, _ = self._request(
            "POST", "/api/auth/login",
            payload={"username": "paint-user", "password": "a sufficiently long passphrase"},
            origin="https://attacker.example",
        )
        self.assertEqual(status, 403)

        status, payload, headers = self._request(
            "POST", "/api/auth/login",
            payload={"username": "paint-user", "password": "a sufficiently long passphrase"},
            origin=self.base_url,
        )
        self.assertEqual(status, 200)
        self.assertTrue(payload["authenticated"])
        set_cookie = headers.get("Set-Cookie", "")
        self.assertIn("HttpOnly", set_cookie)
        self.assertIn("SameSite=Strict", set_cookie)
        self.assertIn("Secure", set_cookie)
        cookie = set_cookie.split(";", 1)[0]

        status, payload, _ = self._request("GET", "/api/career/applications", cookie=cookie)
        self.assertEqual(status, 403)
        self.assertIn("не подключён", payload["error"])

        status, _, _ = self._request("GET", "/angel-paint/app/")
        self.assertNotEqual(status, 403)

        status, _, headers = self._request("GET", "/", cookie=cookie)
        self.assertEqual(status, 302)
        self.assertEqual(headers.get("Location"), "/angel-paint/app/")

        status, payload, headers = self._request("POST", "/api/auth/logout", cookie=cookie, origin=self.base_url)
        self.assertEqual(status, 200)
        self.assertFalse(payload["authenticated"])
        self.assertIn("Max-Age=0", headers.get("Set-Cookie", ""))

        status, payload, _ = self._request("GET", "/api/auth/session", cookie=cookie)
        self.assertEqual(status, 200)
        self.assertFalse(payload["authenticated"])

    def test_admin_user_management_is_limited_to_admins_and_released_modules(self):
        status, payload, headers = self._request("GET", "/api/auth/users")
        self.assertEqual(status, 401)
        self.assertIn("Войди", payload["error"])
        self.assertEqual(headers.get(AUTH_REQUIRED_HEADER), "true")

        regular_login = self.auth.login("paint-user", "a sufficiently long passphrase")
        self.assertIsNotNone(regular_login)
        regular_cookie = f"entropy_session={regular_login[0]}"
        status, payload, headers = self._request(
            "GET", "/api/auth/users", cookie=regular_cookie
        )
        self.assertEqual(status, 403)
        self.assertIn("администратору", payload["error"])
        self.assertIsNone(headers.get(AUTH_REQUIRED_HEADER))
        status, _, _ = self._request(
            "POST",
            "/api/auth/users",
            payload={
                "username": "blocked-user",
                "password": "another sufficiently long passphrase",
                "skills": ["angel_paint"],
            },
            cookie=regular_cookie,
            origin=self.base_url,
        )
        self.assertEqual(status, 403)

        self.auth.create_user(
            "manager-admin",
            "an administrator passphrase long enough",
            (),
            is_admin=True,
        )
        admin_login = self.auth.login(
            "manager-admin", "an administrator passphrase long enough"
        )
        self.assertIsNotNone(admin_login)
        admin_cookie = f"entropy_session={admin_login[0]}"

        status, _, _ = self._request(
            "POST",
            "/api/auth/users",
            payload={
                "username": "blocked-origin-user",
                "password": "another sufficiently long passphrase",
                "skills": ["angel_paint"],
            },
            cookie=admin_cookie,
            origin="https://attacker.example",
        )
        self.assertEqual(status, 403)

        status, payload, _ = self._request(
            "POST",
            "/api/auth/users",
            payload={
                "username": "new-paint-user",
                "password": "another sufficiently long passphrase",
                "skills": ["angel_paint"],
                "is_admin": True,
            },
            cookie=admin_cookie,
            origin=self.base_url,
        )
        self.assertEqual(status, 201)
        created_user = payload["user"]
        self.assertEqual(created_user["skills"], ["angel_paint"])
        self.assertFalse(created_user["is_admin"])
        created_user_login = self.auth.login(
            "new-paint-user", "another sufficiently long passphrase"
        )
        self.assertIsNotNone(created_user_login)

        status, payload, _ = self._request(
            "GET", "/api/auth/users", cookie=admin_cookie
        )
        self.assertEqual(status, 200)
        listed_user = next(
            user for user in payload["users"] if user["id"] == created_user["id"]
        )
        self.assertEqual(listed_user["skills"], ["angel_paint"])

        update_url = f"/api/auth/users/{created_user['id']}/skills"
        status, payload, _ = self._request(
            "PUT",
            update_url,
            payload={"skills": []},
            cookie=admin_cookie,
            origin=self.base_url,
        )
        self.assertEqual(status, 200)
        self.assertTrue(payload["updated"])
        status, payload, _ = self._request(
            "GET",
            "/api/auth/session",
            cookie=f"entropy_session={created_user_login[0]}",
        )
        self.assertEqual(status, 200)
        self.assertFalse(payload["authenticated"])
        status, payload, _ = self._request(
            "GET",
            "/api/angel-paint/boards",
            cookie=f"entropy_session={created_user_login[0]}",
        )
        self.assertEqual(status, 401)

        replacement_login = self.auth.login(
            "new-paint-user", "another sufficiently long passphrase"
        )
        self.assertIsNotNone(replacement_login)
        self.assertEqual(replacement_login[1]["skills"], [])
        status, payload, _ = self._request(
            "GET",
            "/api/angel-paint/boards",
            cookie=f"entropy_session={replacement_login[0]}",
        )
        self.assertEqual(status, 403)
        self.assertIn("не подключён", payload["error"])

        status, payload, _ = self._request(
            "PUT",
            update_url,
            payload={"skills": ["career"]},
            cookie=admin_cookie,
            origin=self.base_url,
        )
        self.assertEqual(status, 400)
        self.assertIn("нельзя подключить", payload["error"])

    def test_account_can_change_its_own_password_and_all_sessions_are_revoked(self):
        login = self.auth.login("paint-user", "a sufficiently long passphrase")
        self.assertIsNotNone(login)
        _, user = login
        other_user = self.auth.create_user(
            "other-paint-user", "another sufficiently long passphrase", ["angel_paint"]
        )
        another_login = self.auth.login("paint-user", "a sufficiently long passphrase")
        self.assertIsNotNone(another_login)
        another_token, _ = another_login
        current_login = self.auth.login("paint-user", "a sufficiently long passphrase")
        self.assertIsNotNone(current_login)
        current_token, _ = current_login

        status, payload, headers = self._request(
            "POST",
            "/api/auth/password",
            payload={
                "user_id": other_user["id"],
                "current_password": "a sufficiently long passphrase",
                "new_password": "a new sufficiently long passphrase",
            },
            cookie=f"entropy_session={current_token}",
            origin=self.base_url,
        )

        self.assertEqual(status, 200)
        self.assertFalse(payload["authenticated"])
        self.assertIn("Max-Age=0", headers.get("Set-Cookie", ""))
        self.assertIsNone(self.auth.session(current_token))
        self.assertIsNone(self.auth.session(another_token))
        self.assertIsNone(self.auth.login("paint-user", "a sufficiently long passphrase"))
        replacement_login = self.auth.login(
            "paint-user", "a new sufficiently long passphrase"
        )
        self.assertIsNotNone(replacement_login)
        self.assertEqual(replacement_login[1]["id"], user["id"])
        self.assertIsNotNone(
            self.auth.login("other-paint-user", "another sufficiently long passphrase")
        )

    def test_password_change_rejects_bad_old_password_and_untrusted_origin(self):
        login = self.auth.login("paint-user", "a sufficiently long passphrase")
        self.assertIsNotNone(login)
        token, _ = login
        cookie = f"entropy_session={token}"
        payload = {
            "current_password": "incorrect current password",
            "new_password": "a new sufficiently long passphrase",
        }

        status, response, headers = self._request(
            "POST", "/api/auth/password", payload=payload, cookie=cookie, origin=self.base_url
        )
        self.assertEqual(status, 401)
        self.assertIn("Текущий пароль неверен", response["error"])
        self.assertIsNone(headers.get(AUTH_REQUIRED_HEADER))
        self.assertIsNotNone(self.auth.session(token))

        status, response, _ = self._request(
            "POST",
            "/api/auth/password",
            payload={
                "current_password": "a sufficiently long passphrase",
                "new_password": "a new sufficiently long passphrase",
            },
            cookie=cookie,
            origin="https://attacker.example",
        )
        self.assertEqual(status, 403)
        self.assertIn("локального рабочего пространства", response["error"])
        self.assertIsNotNone(self.auth.session(token))

    def test_password_change_requires_an_authenticated_account(self):
        status, payload, headers = self._request(
            "POST",
            "/api/auth/password",
            payload={
                "current_password": "a sufficiently long passphrase",
                "new_password": "a new sufficiently long passphrase",
            },
            origin=self.base_url,
        )

        self.assertEqual(status, 401)
        self.assertIn("Войди", payload["error"])
        self.assertEqual(headers.get(AUTH_REQUIRED_HEADER), "true")

    def test_authenticated_public_https_origin_passes_proxy_guard(self):
        status, payload, _ = self._request(
            "GET",
            "/api/auth/session",
            origin="https://paint.example.test",
            host_header="paint.example.test",
            forwarded_proto="https",
        )
        self.assertEqual(status, 200)
        self.assertTrue(payload["auth_enabled"])
        self.assertFalse(payload["authenticated"])

    def test_liveness_endpoint_remains_available_when_login_is_enabled(self):
        status, payload, _ = self._request("GET", "/health/live")
        self.assertEqual(status, 200)
        self.assertEqual(payload, {"status": "ok"})

    def test_login_is_rate_limited_per_name_and_client_ip(self):
        for _ in range(6):
            status, _, _ = self._request(
                "POST",
                "/api/auth/login",
                payload={"username": "unknown-user", "password": "bad passphrase"},
                origin=self.base_url,
            )
            self.assertEqual(status, 401)
        status, payload, headers = self._request(
            "POST",
            "/api/auth/login",
            payload={"username": "unknown-user", "password": "bad passphrase"},
            origin=self.base_url,
        )
        self.assertEqual(status, 429)
        self.assertIn("15 минут", payload["error"])
        self.assertEqual(headers.get("Retry-After"), "900")


if __name__ == "__main__":
    unittest.main()
