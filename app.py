"""Small local Entropy prototype."""

from __future__ import annotations

import json
import ipaddress
import logging
import os
import signal
from http.cookies import SimpleCookie
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import BoundedSemaphore, Lock
from urllib.parse import urlparse

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

ROOT = Path(__file__).resolve().parent
from entropy_app.dotenv import load_env_file

if __name__ == "__main__":
    load_env_file(ROOT / ".env")

from entropy_app.agents import build_agent_provider
from entropy_app.auth import AuthError, AuthService, AVAILABLE_SKILLS, RELEASED_USER_SKILLS, SESSION_COOKIE
from entropy_app.chat_service import process_chat_turn
from entropy_app.career_context import (
    career_tracker_source,
    load_career_tracker_context,
)
from entropy_app.chat_jobs import chat_runtime_identity, dispatch_queued_chat_turn_jobs
from entropy_app.database import create_database_engine
from entropy_app.project_context import (
    load_project_context as _load_project_context,
    project_context_sources as _project_context_sources,
)
from entropy_app.miniapp import CATALOG, miniapp_preview_enabled, telegram_user_id
from entropy_app.memory_http import (
    handle_memory_content,
    handle_memory_get,
    handle_memory_preference,
)
from entropy_app.career_http import (
    handle_career_delete,
    handle_career_get,
    handle_career_patch,
    handle_career_post,
)
from entropy_app.chat_http import (
    ChatRouteServices,
    handle_chat_turn_get,
    handle_chat_post,
)
from entropy_app.http_errors import RequestBodyError
from entropy_app.login_rate_limit import LoginAttempt, LoginAttemptLimiter
from entropy_app.order_http import handle_miniapp_order, handle_n8n_event
from entropy_app.workspace_agent_http import handle_workspace_agent_event
from entropy_app.observability_http import (
    handle_observability_get,
)
from entropy_app.rag_http import handle_rag_search
from entropy_app.task_context import (
    format_psyche_review,
    load_psyche_context as _load_psyche_context,
    task_follow_up_context,
)
from entropy_app.workspace_http import handle_workspace_get
from entropy_app import n8n, rag, rag_context
from entropy_app.n8n_outbox import N8nOutboxWorker
from entropy_app.store import Store
from entropy_app.telegram_bot import TelegramBotPoller, token_configured as telegram_token_configured


BUILT_FRONTEND = ROOT / "frontend" / "dist"
API_CONTRACT_VERSION = 5
API_CONTRACT_HEADER = "X-Entropy-API-Contract"
AUTH_REQUIRED_HEADER = "X-Entropy-Auth-Required"
FRONTEND_BUILD_MISSING_HTML = """<!doctype html>
<html lang="ru">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="color-scheme" content="dark">
  <title>Entropy · frontend не собран</title>
  <style>
    :root { color-scheme: dark; font: 16px/1.6 system-ui, sans-serif; background: #0c0e13; color: #eef0f7; }
    body { min-height: 100vh; margin: 0; display: grid; place-items: center; }
    main { width: min(620px, calc(100% - 40px)); padding: 32px; border: 1px solid #29303c; border-radius: 16px; background: #12151c; }
    .brand { color: #a995ff; font-size: 13px; letter-spacing: .14em; text-transform: uppercase; }
    h1 { margin: 18px 0 8px; font-size: clamp(26px, 5vw, 36px); line-height: 1.15; }
    p { color: #aab1c0; }
    code { color: #e5dfff; }
    pre { overflow-x: auto; padding: 14px 16px; border: 1px solid #303747; border-radius: 10px; background: #0b0d12; color: #d8ddeb; }
    a { color: #b6a8ff; }
  </style>
</head>
<body>
  <main>
    <div class="brand">Entropy · локальный запуск</div>
    <h1>Актуальный интерфейс ещё не собран</h1>
    <p>Backend запущен, но React frontend не найден. Старый прототип скрыт, чтобы не вводить тебя в заблуждение.</p>
    <p>Для разработки открой Vite в папке <code>frontend</code>:</p>
    <pre>npm run dev -- --port 5174 --strictPort</pre>
    <p>Чтобы backend отдавал интерфейс сам, собери его и перезапусти Python:</p>
    <pre>npm run build</pre>
    <p><a href="/health">Проверить состояние backend</a></p>
  </main>
</body>
</html>"""
CAREER_CONVERSATION_ID = "entropy-career-workspace"
DATABASE_ENGINE = create_database_engine()
STORE = Store(DATABASE_ENGINE)
AUTH = AuthService(DATABASE_ENGINE)
AUTH_LOGIN_LIMITER = LoginAttemptLimiter()
AGENTS = build_agent_provider()
TURN_WORKER_COUNT = 3
MAX_QUEUED_TURNS = 3
TURN_CAPACITY = BoundedSemaphore(TURN_WORKER_COUNT + MAX_QUEUED_TURNS)
TURN_ADMISSION_LOCK = Lock()
ACTIVE_CONVERSATION_TURNS: set[str] = set()
WORKERS = ThreadPoolExecutor(max_workers=TURN_WORKER_COUNT, thread_name_prefix="entropy-task")


def _claim_chat_turn(conversation_id: str) -> str | None:
    """Reserve capacity and prevent overlapping turns in the same conversation."""
    with TURN_ADMISSION_LOCK:
        if conversation_id in ACTIVE_CONVERSATION_TURNS:
            return "conversation_busy"
        if not TURN_CAPACITY.acquire(blocking=False):
            return "capacity_full"
        ACTIVE_CONVERSATION_TURNS.add(conversation_id)
    return None


def _release_chat_turn(conversation_id: str) -> None:
    with TURN_ADMISSION_LOCK:
        if conversation_id not in ACTIVE_CONVERSATION_TURNS:
            return
        ACTIVE_CONVERSATION_TURNS.remove(conversation_id)
        TURN_CAPACITY.release()


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def private_context_root() -> Path:
    """Resolve the configured directory holding local memory and profile files."""
    configured = os.environ.get("ENTROPY_CONTEXT_DATA_DIR", "").strip()
    if not configured:
        return ROOT / "data"
    return Path(configured).expanduser().resolve()


def project_context_sources(
    workspace: str = "general",
    preferences: dict[str, bool] | None = None,
) -> list[dict]:
    """Keep the historical app-level entry point while delegating file policy."""
    sources = _project_context_sources(
        ROOT,
        workspace,
        preferences,
        private_context_root=private_context_root(),
    )
    if workspace == "career":
        sources.append(career_tracker_source(STORE, preferences or {}))
    return sources


def load_project_context(workspace: str = "general") -> str:
    """Load project guidance plus the local continuity memory for the model."""
    return _load_project_context(
        ROOT,
        workspace,
        STORE.list_memory_source_preferences(workspace),
        private_context_root=private_context_root(),
    )


def load_career_rag_context(question: str) -> tuple[str, list[str]]:
    return rag_context.load_career_rag_context(question, rag_client=rag, store=STORE)


_strip_rag_source_metadata = rag_context._strip_rag_source_metadata
_display_rag_source_title = rag_context._display_rag_source_title
_rag_reference_fingerprint = rag_context._rag_reference_fingerprint


def answer_product_question(question: str) -> str:
    return rag_context.answer_product_question(
        question, rag_client=rag, store=STORE, agents=AGENTS
    )


def load_psyche_context() -> str:
    """Keep the app-level loader while making its filesystem boundary explicit."""
    return _load_psyche_context(ROOT)


def run_turn(
    turn_id: str,
    conversation_id: str,
    request_text: str,
    workspace: str = "general",
    entropy_output_tokens: int | None = None,
    veltrics_output_tokens: int | None = None,
    psyche_output_tokens: int | None = None,
    follow_up_task_id: str | None = None,
    timezone_offset_minutes: int | None = None,
) -> None:
    """Keep the worker entry point stable while supplying current services explicitly."""
    job_claimed = STORE.claim_chat_turn_job(turn_id)
    if job_claimed is False:
        return
    try:
        process_chat_turn(
            turn_id,
            conversation_id,
            request_text,
            workspace,
            entropy_output_tokens,
            veltrics_output_tokens,
            psyche_output_tokens,
            follow_up_task_id,
            store=STORE,
            agents=AGENTS,
            load_project_context=load_project_context,
            load_career_rag_context=load_career_rag_context,
            task_follow_up_context=task_follow_up_context,
            load_psyche_context=load_psyche_context,
            format_psyche_review=format_psyche_review,
            load_career_tracker_context=lambda: load_career_tracker_context(
                STORE, timezone_offset_minutes=timezone_offset_minutes,
            ),
        )
    finally:
        if job_claimed:
            status = STORE.get_chat_turn_status(turn_id)
            if status in {"completed", "failed", "interrupted"}:
                STORE.finish_chat_turn_job(turn_id, status)


def _chat_runtime_identity() -> dict[str, str | None]:
    return chat_runtime_identity(AGENTS)


def _dispatch_queued_chat_turn_jobs() -> int:
    """Keep app startup wiring separate from persisted-job recovery."""
    return dispatch_queued_chat_turn_jobs(
        STORE,
        AGENTS,
        WORKERS,
        run_turn,
        _claim_chat_turn,
        _release_chat_turn,
    )


class EntropyHandler(SimpleHTTPRequestHandler):
    server_version = "EntropyLocal/0.1"
    REQUEST_BODY_TIMEOUT_SECONDS = 10.0

    def _get_store(self) -> Store:
        """Resolve the current store so route handlers and tests share one boundary."""
        return STORE

    def _telegram_token_configured(self, token: str | None = None) -> bool:
        return telegram_token_configured(token)

    def _telegram_user_id(self, init_data: str, bot_token: str) -> str:
        return telegram_user_id(init_data, bot_token)

    def __init__(self, *args, **kwargs):
        # Serve only the current React build. The archived static prototype is
        # intentionally outside the HTTP document root.
        super().__init__(*args, directory=str(BUILT_FRONTEND), **kwargs)

    def log_message(self, format: str, *args) -> None:
        client_ip = self.client_address[0] if self.client_address else "-"
        print(f"[{utc_now()}] {client_ip} {format % args}")

    def log_request(self, code="-", size="-") -> None:
        """Keep query-string values such as career searches out of access logs."""
        if isinstance(code, int):
            code = str(code)
        request_target = urlparse(self.path).path or "/"
        request_line = (
            f"{self.command or '-'} {request_target} "
            f"{self.request_version or '-'}"
        )
        if size is None:
            self.log_message('"%s" %s', request_line, code)
        else:
            self.log_message('"%s" %s %s', request_line, code, size)

    def end_headers(self) -> None:
        if not urlparse(self.path).path.startswith("/api/"):
            self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def _json(
        self,
        payload: dict,
        status: int = 200,
        extra_headers: list[tuple[str, str]] | None = None,
    ) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header(API_CONTRACT_HEADER, str(API_CONTRACT_VERSION))
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for name, value in extra_headers or []:
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def _auth_token(self) -> str | None:
        try:
            cookies = SimpleCookie(self.headers.get("Cookie", ""))
            morsel = cookies.get(SESSION_COOKIE)
            return morsel.value if morsel else None
        except Exception:
            return None

    def _auth_user(self) -> dict | None:
        return AUTH.session(self._auth_token()) if AUTH.enabled() else None

    def _auth_session_payload(self) -> dict:
        if not AUTH.enabled():
            return {
                "auth_enabled": False,
                "authenticated": True,
                "user": {
                    "id": "local",
                    "username": "local",
                    "is_admin": True,
                    "skills": sorted(AVAILABLE_SKILLS),
                },
            }
        user = self._auth_user()
        return {"auth_enabled": True, "authenticated": user is not None, "user": user}

    def _same_origin_auth_request(self) -> bool:
        origin = self.headers.get("Origin")
        if not origin:
            return True
        parsed = urlparse(origin)
        return parsed.scheme in {"http", "https"} and parsed.netloc.lower() == self.headers.get("Host", "").lower()

    def _auth_cookie(self, token: str | None, *, expired: bool = False) -> str:
        parts = [f"{SESSION_COOKIE}={token or ''}", "Path=/", "HttpOnly", "SameSite=Strict"]
        if AUTH.cookie_secure():
            parts.append("Secure")
        if expired:
            parts.append("Max-Age=0")
        else:
            parts.append(f"Max-Age={int(AUTH.session_ttl().total_seconds())}")
        return "; ".join(parts)

    def _begin_auth_login_attempt(self, username: str) -> LoginAttempt | None:
        return AUTH_LOGIN_LIMITER.begin_attempt(self._auth_login_client_ip(), username)

    def _auth_login_client_ip(self) -> str:
        # The frontend Nginx container is the backend's network peer in Compose.
        # It overwrites X-Real-IP with the connecting browser's address.
        forwarded = self.headers.get("X-Real-IP", "").strip()
        try:
            return str(ipaddress.ip_address(forwarded)) if forwarded else self.client_address[0]
        except ValueError:
            return self.client_address[0]

    def _required_skill(self, path: str) -> str | None:
        if path.startswith("/api/angel-paint/"):
            return "angel_paint"
        if path.startswith("/api/miniapp/"):
            return "miniapp"
        if path.startswith("/api/career/applications") or path.startswith("/api/career/action-items"):
            return "career"
        if path.startswith("/api/memory"):
            return "memory"
        if path.startswith("/api/observability/"):
            return "argus"
        if path.startswith("/api/tasks/"):
            return "tasks"
        if path.startswith("/api/conversations/") or path.startswith("/api/chat/turns/"):
            return "chat"
        if path in {"/api/state", "/api/chat", "/api/workspace", "/api/conversations/history"}:
            return "chat"
        return None

    def _require_api_access(self, method: str, path: str) -> bool:
        if not path.startswith("/api/") or not AUTH.enabled() or path in {
            "/api/auth/session",
            "/api/auth/login",
            "/health",
            "/health/live",
        }:
            return False
        if method == "POST" and path in {"/api/observability/events", "/api/workspace-agent/events"}:
            # These server-to-server callbacks have their own independent tokens.
            return False
        user = self._auth_user()
        if user is None:
            self._json(
                {"error": "Войди в Entropy, чтобы продолжить."},
                401,
                [(AUTH_REQUIRED_HEADER, "true")],
            )
            return True
        if user["is_admin"] or path in {"/api/auth/logout", "/api/auth/password"}:
            return False
        if path.startswith("/api/auth/users"):
            self._json({"error": "Управление пользователями доступно администратору."}, 403)
            return True
        skill = self._required_skill(path)
        if skill is None or skill not in user["skills"]:
            self._json({"error": "Этот модуль не подключён к аккаунту."}, 403)
            return True
        if skill not in RELEASED_USER_SKILLS:
            self._json(
                {"error": "Для этого модуля ещё не настроено раздельное хранилище аккаунтов."},
                403,
            )
            return True
        return False

    def _guard_document_access(self, path: str) -> bool:
        if not AUTH.enabled() or path not in {"/", "/index.html", "/argus", "/miniapp"}:
            return False
        user = self._auth_user()
        if user and user["is_admin"]:
            return False
        # Legacy workspace records are shared. Non-admin sessions stay inside
        # the isolated module until those records gain per-user ownership.
        self.send_response(302)
        self.send_header("Location", "/angel-paint/app/")
        self.send_header("Content-Length", "0")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        return True

    def _read_json(self, max_bytes: int = 64_000) -> object:
        if self.headers.get("Transfer-Encoding") is not None:
            self.close_connection = True
            raise RequestBodyError("Transfer-Encoding request bodies are not supported.")

        get_all = getattr(self.headers, "get_all", None)
        content_lengths = get_all("Content-Length", []) if callable(get_all) else []
        if len(content_lengths) > 1:
            self.close_connection = True
            raise RequestBodyError("Multiple Content-Length headers are not supported.")
        raw_length = (
            content_lengths[0]
            if content_lengths
            else self.headers.get("Content-Length", "0")
        ).strip()
        if not raw_length.isascii() or not raw_length.isdecimal():
            self._discard_rejected_request_body()
            raise RequestBodyError("Content-Length must be a non-negative integer.")
        if len(raw_length) > 6:
            self._discard_rejected_request_body()
            raise RequestBodyError("Request body is too large.", status=413)
        length = int(raw_length)
        if length > max_bytes:
            self._discard_rejected_request_body()
            raise RequestBodyError("Request body is too large.", status=413)

        previous_timeout = self.connection.gettimeout()
        try:
            self.connection.settimeout(self.REQUEST_BODY_TIMEOUT_SECONDS)
            raw = self.rfile.read(length)
        except TimeoutError as error:
            self.close_connection = True
            raise RequestBodyError("Request body timed out.", status=408) from error
        except OSError as error:
            self.close_connection = True
            raise RequestBodyError("Could not read request body.") from error
        finally:
            try:
                self.connection.settimeout(previous_timeout)
            except OSError:
                self.close_connection = True

        if len(raw) != length:
            self.close_connection = True
            raise RequestBodyError("Request body ended before Content-Length bytes arrived.")
        return json.loads(raw.decode("utf-8")) if raw else {}

    def _discard_rejected_request_body(self, max_bytes: int = 512_000) -> None:
        """Drain a bounded rejected body so the client can read the HTTP error."""
        if self.headers.get("Transfer-Encoding"):
            self.close_connection = True
            return

        raw_length = self.headers.get("Content-Length", "0").strip()
        if not raw_length.isascii() or not raw_length.isdecimal() or len(raw_length) > 6:
            self.close_connection = True
            return

        length = int(raw_length)
        if length > max_bytes:
            self.close_connection = True
            return
        if length == 0:
            return

        previous_timeout = self.connection.gettimeout()
        try:
            self.connection.settimeout(1.0)
            body = self.rfile.read(length)
        except OSError:
            self.close_connection = True
            return
        finally:
            try:
                self.connection.settimeout(previous_timeout)
            except OSError:
                self.close_connection = True

        if len(body) != length:
            self.close_connection = True

    def _is_cloudflare_request(self) -> bool:
        """Detect requests arriving through a Cloudflare edge or tunnel."""
        return bool(
            self.headers.get("CF-Ray", "").strip()
            or self.headers.get("CF-Connecting-IP", "").strip()
        )

    def _reject_untrusted_private_api(self, method: str, path: str) -> bool:
        """Keep private API data local while allowing separately validated public routes."""
        if not path.startswith("/api/"):
            return False

        public_routes = {
            ("GET", "/api/miniapp/catalog"),
            ("POST", "/api/miniapp/orders"),
            ("POST", "/api/observability/events"),
        }
        if (method, path) in public_routes:
            return False

        if not self._is_cloudflare_request() and self._has_local_browser_origin():
            return False

        self._discard_rejected_request_body()
        self._json({"error": "Этот API доступен только из локального рабочего пространства Entropy."}, 403)
        return True

    def _configured_local_frontend_port(self) -> int | None:
        """Return the optional Compose host port used by the local browser UI."""
        try:
            port = int(os.environ.get("ENTROPY_LOCAL_FRONTEND_PORT", ""))
        except ValueError:
            return None
        return port if 1 <= port <= 65535 else None

    def _has_local_browser_origin(self) -> bool:
        """Reject browser form/fetch requests from unrelated sites to the loopback API."""
        origin = self.headers.get("Origin")
        if not origin:
            # Command-line clients such as the documented PowerShell calls have no Origin.
            return True
        parsed = urlparse(origin)
        if AUTH.enabled() and (
            parsed.scheme == "https"
            and parsed.netloc.lower() == self.headers.get("Host", "").lower()
            and self.headers.get("X-Forwarded-Proto", "").lower() == "https"
        ):
            # Public browser access is allowed only through the configured TLS
            # reverse proxy. Authentication is still required on private APIs.
            return True
        if (
            parsed.scheme != "http"
            or parsed.hostname not in {"localhost", "127.0.0.1", "::1"}
            or parsed.path not in {"", "/"}
            or parsed.query
            or parsed.fragment
            or parsed.username
            or parsed.password
        ):
            return False
        try:
            port = parsed.port
        except ValueError:
            return False
        allowed_ports = {5173, 5174}
        frontend_port = self._configured_local_frontend_port()
        if frontend_port is not None:
            allowed_ports.add(frontend_port)
        try:
            allowed_ports.add(int(os.environ.get("ENTROPY_PORT", "8765")))
        except ValueError:
            pass
        return port in allowed_ports

    def _is_local_preview_request(self) -> bool:
        if self._is_cloudflare_request():
            return False
        try:
            if not ipaddress.ip_address(self.client_address[0]).is_loopback:
                return False
        except ValueError:
            return False
        origin = urlparse(self.headers.get("Origin", ""))
        try:
            origin_port = origin.port
        except ValueError:
            return False
        allowed_ports = {5173, 5174, 8765, 8767}
        frontend_port = self._configured_local_frontend_port()
        if frontend_port is not None:
            allowed_ports.add(frontend_port)
        if miniapp_preview_enabled():
            try:
                configured_port = int(os.environ.get("ENTROPY_PORT", "8765"))
            except ValueError:
                configured_port = 0
            if 1 <= configured_port <= 65535:
                allowed_ports.add(configured_port)
        return (
            origin.scheme == "http"
            and origin.hostname in {"127.0.0.1", "localhost", "::1"}
            and origin_port in allowed_ports
        )

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if self._reject_untrusted_private_api("GET", path):
            return
        if path == "/api/auth/session":
            self._json(self._auth_session_payload())
            return
        if self._require_api_access("GET", path):
            return
        if self._guard_document_access(path):
            return
        if path == "/api/auth/users":
            if not self._same_origin_auth_request():
                self._json({"error": "Недопустимый источник запроса."}, 403)
                return
            self._json({"users": AUTH.list_users()})
            return
        if path == "/health" and self._is_cloudflare_request():
            self._json(
                {"error": "Подробная проверка состояния доступна только локально."},
                403,
            )
            return
        if path == "/health/live":
            # Liveness must remain independent of PostgreSQL. Kubernetes should
            # not restart a healthy process just because its dependency is down.
            self._json({"status": "ok"})
            return
        if path == "/health":
            try:
                with DATABASE_ENGINE.connect() as connection:
                    connection.execute(text("SELECT 1"))
            except SQLAlchemyError:
                self._json({"status": "unavailable", "database": "unavailable"}, 503)
                return
            self._json(
                {
                    "status": "ok",
                    "database": "ok",
                    "api_contract_version": API_CONTRACT_VERSION,
                }
            )
            return
        if path == "/api/memory":
            handle_memory_get(
                self,
                urlparse(self.path).query,
                project_context_sources,
                model_requests_enabled=AGENTS.mode == "openai-live",
            )
            return
        if path == "/api/miniapp/catalog":
            self._json(
                {
                    "api_contract_version": API_CONTRACT_VERSION,
                    "products": CATALOG,
                    "telegram_configured": telegram_token_configured(),
                    "preview_enabled": miniapp_preview_enabled(),
                }
            )
            return
        if path == "/api/observability/events":
            handle_observability_get(
                self,
                urlparse(self.path).query,
                STORE,
                api_contract_version=API_CONTRACT_VERSION,
                runtime_mode=AGENTS.mode,
                rag_configured=rag.ready(),
                n8n_configured=n8n.configured(),
                n8n_event_token_configured=n8n.event_token_configured(),
                telegram_configured=telegram_token_configured(),
            )
            return
        if handle_career_get(self, path, urlparse(self.path).query):
            return
        if handle_chat_turn_get(self, path, STORE):
            return
        runtime_state = None
        if path == "/api/state":
            runtime_state = {
                "api_contract_version": API_CONTRACT_VERSION,
                "mode": AGENTS.mode,
                "model": getattr(AGENTS, "model", None),
                "output_token_caps": {
                    "entropy": AGENTS.entropy_output_tokens,
                    "veltrics": AGENTS.veltrics_output_tokens,
                    "psyche": AGENTS.psyche_output_tokens,
                },
            }
        if handle_workspace_get(
            self,
            path,
            urlparse(self.path).query,
            STORE,
            runtime_state=runtime_state,
        ):
            return
        if path in {"/", "/index.html", "/argus", "/miniapp"}:
            if not (BUILT_FRONTEND / "index.html").is_file():
                body = FRONTEND_BUILD_MISSING_HTML.encode("utf-8")
                self.send_response(503)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)
                return
            self.path = "/index.html"
        return super().do_GET()

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        if self._reject_untrusted_private_api("POST", path):
            return
        if path == "/api/auth/login":
            if not AUTH.enabled():
                self._json({"error": "Вход с паролем не включён."}, 404)
                return
            if not self._same_origin_auth_request():
                self._json({"error": "Недопустимый источник запроса."}, 403)
                return
            try:
                payload = self._read_json(max_bytes=4_096)
                if not isinstance(payload, dict):
                    raise RequestBodyError("Тело запроса должно быть объектом JSON.")
                username = payload.get("username", "")
                password = payload.get("password", "")
                username_key = username if isinstance(username, str) else ""
                attempt = self._begin_auth_login_attempt(username_key)
                if attempt is None:
                    self._json(
                        {"error": "Слишком много попыток. Подожди 15 минут."},
                        429,
                        [("Retry-After", str(int(AUTH_LOGIN_LIMITER.window_seconds)))],
                    )
                    return
                try:
                    result = AUTH.login(username, password)
                except Exception:
                    attempt.finish("cancelled")
                    raise
            except (RequestBodyError, ValueError) as error:
                self._json({"error": str(error)}, getattr(error, "status", 400))
                return
            if not result:
                attempt.finish("failed")
                self._json({"error": "Неверное имя пользователя или пароль."}, 401)
                return
            token, user = result
            attempt.finish("succeeded")
            self._json(
                {"authenticated": True, "user": user},
                extra_headers=[("Set-Cookie", self._auth_cookie(token))],
            )
            return
        if self._require_api_access("POST", path):
            return
        if path == "/api/auth/logout":
            if not self._same_origin_auth_request():
                self._json({"error": "Недопустимый источник запроса."}, 403)
                return
            AUTH.logout(self._auth_token())
            self._json(
                {"authenticated": False},
                extra_headers=[("Set-Cookie", self._auth_cookie(None, expired=True))],
            )
            return
        if path == "/api/auth/password":
            if not self._same_origin_auth_request():
                self._json({"error": "Недопустимый источник запроса."}, 403)
                return
            try:
                payload = self._read_json(max_bytes=4_096)
                if not isinstance(payload, dict):
                    raise RequestBodyError("Тело запроса должно быть объектом JSON.")
                user = self._auth_user()
                if user is None:
                    self._json({"error": "Сеанс истёк. Войди снова."}, 401)
                    return
                username = user["username"]
                attempt = self._begin_auth_login_attempt(username)
                if attempt is None:
                    self._json(
                        {"error": "Слишком много попыток. Подожди 15 минут."},
                        429,
                        [("Retry-After", str(int(AUTH_LOGIN_LIMITER.window_seconds)))],
                    )
                    return
                try:
                    changed = AUTH.change_password(
                        user["id"],
                        payload.get("current_password"),
                        payload.get("new_password"),
                    )
                except Exception:
                    attempt.finish("cancelled")
                    raise
            except (AuthError, RequestBodyError) as error:
                self._json({"error": str(error)}, getattr(error, "status", 400))
                return
            if not changed:
                attempt.finish("failed")
                self._json({"error": "Текущий пароль неверен."}, 401)
                return
            attempt.finish("succeeded")
            self._json(
                {"authenticated": False},
                extra_headers=[("Set-Cookie", self._auth_cookie(None, expired=True))],
            )
            return
        if path == "/api/auth/users":
            if not self._same_origin_auth_request():
                self._json({"error": "Недопустимый источник запроса."}, 403)
                return
            try:
                payload = self._read_json(max_bytes=8_192)
                if not isinstance(payload, dict):
                    raise RequestBodyError("Тело запроса должно быть объектом JSON.")
                user = AUTH.create_user(
                    payload.get("username"), payload.get("password"), payload.get("skills", [])
                )
            except (AuthError, RequestBodyError) as error:
                self._json({"error": str(error)}, getattr(error, "status", 400))
                return
            self._json({"user": user}, 201)
            return
        if handle_career_post(self, path):
            return
        if path == "/api/memory/preferences":
            handle_memory_preference(self, project_context_sources)
            return
        if path == "/api/memory/content":
            handle_memory_content(self, private_context_root())
            return
        if path == "/api/miniapp/orders":
            handle_miniapp_order(self)
            return
        if path == "/api/rag/search":
            handle_rag_search(self)
            return
        if path == "/api/observability/events":
            handle_n8n_event(self)
            return
        if path == "/api/workspace-agent/events":
            handle_workspace_agent_event(self)
            return
        if path == "/api/chat":
            handle_chat_post(
                self,
                ChatRouteServices(
                    store=STORE,
                    agents=AGENTS,
                    submit_turn=lambda *args: WORKERS.submit(run_turn, *args),
                    claim_turn=_claim_chat_turn,
                    release_turn=_release_chat_turn,
                    runtime_identity=_chat_runtime_identity,
                    career_conversation_id=CAREER_CONVERSATION_ID,
                ),
            )
            return
        self._json({"error": "Not found"}, 404)

    def do_PATCH(self) -> None:
        path = urlparse(self.path).path
        if self._reject_untrusted_private_api("PATCH", path):
            return
        if self._require_api_access("PATCH", path):
            return
        if handle_career_patch(self, path):
            return
        self._json({"error": "Not found"}, 404)

    def do_DELETE(self) -> None:
        path = urlparse(self.path).path
        if self._reject_untrusted_private_api("DELETE", path):
            return
        if self._require_api_access("DELETE", path):
            return
        if handle_career_delete(self, path):
            return
        self._json({"error": "Not found"}, 404)

    def do_PUT(self) -> None:
        path = urlparse(self.path).path
        if self._reject_untrusted_private_api("PUT", path):
            return
        if self._require_api_access("PUT", path):
            return
        prefix = "/api/auth/users/"
        suffix = "/skills"
        if path.startswith(prefix) and path.endswith(suffix):
            if not self._same_origin_auth_request():
                self._json({"error": "Недопустимый источник запроса."}, 403)
                return
            user_id = path[len(prefix):-len(suffix)].strip("/")
            if not user_id or "/" in user_id:
                self._json({"error": "Пользователь не найден."}, 404)
                return
            try:
                payload = self._read_json(max_bytes=4_096)
                if not isinstance(payload, dict):
                    raise RequestBodyError("Тело запроса должно быть объектом JSON.")
                AUTH.update_skills(user_id, payload.get("skills", []))
            except (AuthError, RequestBodyError) as error:
                self._json({"error": str(error)}, getattr(error, "status", 400))
                return
            self._json({"updated": True})
            return
        self._json({"error": "Not found"}, 404)




def _handle_sigterm(_signum, _frame) -> None:
    """Route container termination through the normal cleanup path."""
    raise KeyboardInterrupt


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    host = os.environ.get("ENTROPY_HOST", "127.0.0.1")
    port = int(os.environ.get("ENTROPY_PORT", "8765"))
    server = ThreadingHTTPServer((host, port), EntropyHandler)
    outbox_worker = N8nOutboxWorker(STORE)
    telegram_poller = None
    previous_sigterm_handler = None
    sigterm_handler_installed = False
    try:
        previous_sigterm_handler = signal.signal(signal.SIGTERM, _handle_sigterm)
        sigterm_handler_installed = True
        # Validate every external listener/configuration prerequisite before
        # mutating persisted jobs left by another process.
        telegram_poller = TelegramBotPoller.from_environment(answer_product_question)
        interrupted_work = STORE.interrupt_incomplete_work()
        resumed_turn_count = _dispatch_queued_chat_turn_jobs()
        interrupted_task_count = len(interrupted_work["tasks"])
        interrupted_turn_count = len(interrupted_work["turns"])
        if interrupted_task_count or interrupted_turn_count:
            print(
                "Marked "
                f"{interrupted_task_count} unfinished task(s) and "
                f"{interrupted_turn_count} assistant turn(s) as interrupted; "
                "no automatic retry was started."
            )
        if resumed_turn_count:
            print(
                f"Resubmitted {resumed_turn_count} persisted chat turn(s) that had not started; "
                "already running work was left interrupted."
            )
        outbox_worker.start()
        print(f"Entropy server is ready at http://{host}:{port}")
        print(f"Mode: {AGENTS.mode}; model: {getattr(AGENTS, 'model', 'none')}")
        if telegram_poller:
            telegram_poller.start()
            print("Telegram command polling is enabled.")
        print("Press Ctrl+C to stop.")
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping Entropy.")
    finally:
        if sigterm_handler_installed:
            # Ignore a repeated TERM while cleanup drains active work.
            signal.signal(signal.SIGTERM, signal.SIG_IGN)
        if telegram_poller:
            telegram_poller.stop()
        outbox_worker.stop()
        server.server_close()
        WORKERS.shutdown(wait=True, cancel_futures=True)
        DATABASE_ENGINE.dispose()
        if sigterm_handler_installed:
            signal.signal(signal.SIGTERM, previous_sigterm_handler)



if __name__ == "__main__":
    main()
