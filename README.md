# Entropy

Entropy is a personal AI workspace with one practical first job: help Kars manage a career search. It compares a vacancy with supported profile evidence, prepares a reply draft, and tracks the next step actually taken. Entropy does not submit applications or claim interview outcomes.

The longer-term direction is a personal manager available through several interfaces; the current prototype is a local web workspace. Native mobile, voice, wearables, and glasses are product ideas, not implemented features.

The product vision and initial principles are in [the project charter](docs/CHARTER.md).

The local coding agent can optionally send fixed lifecycle metadata to Argus through a separate loopback-only token. Prompts, diffs, and file contents stay out of the app event store; setup details are in [Local workspace agent](docs/WORKSPACE_AGENT.md).

The host-only coding agent and its limits are documented in [Local workspace agent](docs/WORKSPACE_AGENT.md). Try its local console with `.\scripts\run_workspace_agent.ps1 -Local` after starting Ollama; it proposes one-file diffs and writes only after `/apply ID`. It is a separate process and does not run with the web backend or public Telegram bot.

The current prototype and first-release roadmap are described in [the MVP brief](docs/MVP.md). The longer-term product hypothesis and staged local-agent roadmap are in [product direction](docs/PRODUCT_DIRECTION.md).

The first multi-user module is [Angel Paint](docs/ANGEL_PAINT.md): a drawing workspace built into the Entropy frontend, with account login, local per-account atelier storage, and reusable outline templates. Other existing modules still use the original shared workspace data and are not available to ordinary accounts yet.

**Public deployment is not ready yet.** Angel Paint now uses Fabric.js 7.4.0 and `@erase2d/fabric` 1.2.3. The frontend build and synthetic browser checks pass, and `npm audit --audit-level=high` reports no known vulnerabilities. Compatibility checks cover a standard saved Fabric 5 drawing and a synthetic eraser board, not every historical artwork. Before public access, validate representative saved boards, HTTPS and account setup, backup/restore, and the real domain. See the [Angel Paint deployment notes](docs/ANGEL_PAINT.md).

A separate [server runbook](docs/SERVER_DEPLOYMENT.md) provides authenticated TLS deployment and application backup/restore checks. Add the explicit `compose.live.yaml` overlay for the existing OpenAI provider; the base profile keeps external integrations disabled. Career data remains admin-only. The login page offers a public `/demo/` with browser-only synthetic data and no paid model calls. See the [live release/update procedure](docs/SERVER_LIVE_RELEASE.md) for configuration, the original single-branch Git clone, rollback and certificate renewal. The new release still needs deployment and verification on the real VPS.

The main code boundaries, request flow, local runtime modes, and current scaling limits are mapped in [the architecture guide](docs/ARCHITECTURE.md).

Development conventions are in [AGENTS.md](AGENTS.md); Kars's project-linked learning plan is in [LEARNING.md](LEARNING.md).

## Quick start with Docker

Start Docker Desktop in Linux container mode. Compose uses host ports `8786` and `5185`, separate from direct Python/Vite development on `8765` and `5174`. From the project root, prepare the two private context files only if they do not already exist, then start Compose:

```powershell
New-Item -ItemType Directory -Force .\data | Out-Null
foreach ($name in 'entropy_memory.md', 'career_profile.md') {
    $path = Join-Path .\data $name
    if (-not (Test-Path -LiteralPath $path)) {
        New-Item -ItemType File -Path $path | Out-Null
    }
}
docker compose --env-file .env.docker.example up --build
```

The preparation preserves existing local files and creates empty ones only on a clean clone. Compose refuses to create missing bind-mount paths silently. The explicit `.env.docker.example` selects demo mode without reading the root `.env` for interpolation; variables already set in the current shell still take precedence. Open the workspace at <http://127.0.0.1:5185>. The demo setup uses an isolated PostgreSQL volume; it does not submit paid model requests or start Telegram polling. Stop the containers with `Ctrl+C`, then run `docker compose --env-file .env.docker.example down` to preserve demo data. If either Compose port is occupied, set `ENTROPY_DOCKER_BACKEND_PORT` and `ENTROPY_DOCKER_FRONTEND_PORT` in the current PowerShell window before starting it. Compose passes the selected frontend host port to the backend's loopback-Origin allowlist, so browser writes continue to work on the alternate port.

For Python/Vite development on the Windows PostgreSQL setup, see [the local start runbook](docs/LOCAL_START.md) and [the setup guide](docs/SETUP.md). That path uses `.env`, PostgreSQL, backend `8765`, and frontend `5174`.

For a manual backup of the local Compose PostgreSQL database and an isolated restore rehearsal, use the [backup runbook](docs/BACKUPS.md). Backups contain private application data; this local workflow does not provide encryption, retention, or off-site storage.

GitHub Actions runs actionlint, the Python unit suite, an isolated PostgreSQL Compose backup/restore check, PostgreSQL 16 persistence integration checks against a disposable database, high/critical npm advisory checks, the TypeScript/Vite production build, Docker Compose validation, local Docker image builds, HTTP smoke checks for the unprivileged frontend and an isolated full Compose stack, Kubernetes 1.36 manifest schema validation, and Windows PowerShell 5.1 syntax checks on pushes and pull requests. The backup test creates a tmpfs-backed disposable database, restores its synthetic row into a second database, validates the same archive inside a separate networkless tmpfs container, then removes only its uniquely named CI resources. The PostgreSQL persistence checks apply the current Alembic migrations and exercise career persistence, order idempotency, concurrent outbox leasing, and Argus event recording. The full-stack smoke starts a fresh demo database, applies migrations, checks backend APIs through Nginx, verifies that Cloudflare-tagged requests cannot read private workspace data or use local-preview order creation, confirms that the public Mini App catalog remains available, verifies all three SPA routes, then removes only its CI-owned containers and volume. Third-party actions and validator images are pinned to immutable SHAs/digests. Dependabot checks GitHub Actions, Python, npm, Dockerfile, Compose, and Kubernetes image updates weekly. The workflow does not publish images or use project secrets. In PowerShell, run the main checks from the project root with the project virtual environment and frontend prefix:

```powershell
& .\.venv\Scripts\python.exe -m unittest discover -s tests -v
npm.cmd --prefix frontend run build
```

The optional PostgreSQL integration tests run separately from the SQLite-backed suite. They require `ENTROPY_POSTGRES_TEST_URL` to point to a disposable PostgreSQL database whose name ends in `_test`, with migrations already applied; otherwise unittest marks that class skipped.

The **Отклики** workspace keeps a private, local list of job applications with stages, notes, links, follow-up dates, and a timeline of status changes plus user-recorded actions. Before opening it on an existing local database with direct Python processes, run `& .\.venv\Scripts\python.exe -m alembic upgrade head` from PowerShell; Docker Compose applies migrations on startup. The tracker does not submit applications or expose its API through the public tunnel.

The career welcome screen can prepare a **Что делать дальше?** question without
sending it. In **Память → Поиск работы**, the optional tracker source previews
up to eight planned actions and eight follow-up dates from open applications.
It is off by default and requires confirmation before enabling. Subsequent
career turns receive a fresh snapshot; general chat never receives it. Contact,
notes, job-description and message-draft fields are excluded. Review the titles
before enabling if you put personal details there. This context does not grant
the model tools or permission to change records. Live answer quality still
needs a deliberate rehearsal. If the selected source is unavailable, the server
returns retry/disable guidance before making model or RAG calls.

The current public-demo and funding preparation is in
[launch preparation](docs/LAUNCH_PREPARATION.md); the engineering continuation
record is in [current work](docs/CONTINUATION.md).

After starting the local backend and frontend, run `powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\check_demo.ps1` from the project root to verify the database connection, core APIs, Argus, the mock catalog without prices, main pages, their JavaScript/CSS entry assets, the backend's loaded mode/model, and RAG URL/token readiness using read-only requests. When authentication is enabled, the checker verifies the session endpoint and skips private API probes because it does not submit credentials; public routes and the Cloudflare host guard are still checked. RAG diagnostics show only booleans; they do not reveal the token or verify connectivity/credential matching with n8n and Qdrant. The one-off PowerShell process avoids changing your saved execution policy. A backend with a missing or incompatible API contract version is reported as a failure, with restart steps, rather than looking like a successful current demo.

To verify the local login, cookie session, and logout without changing workspace data, run `powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\check_auth.ps1`. The script prompts for credentials interactively, only accepts loopback addresses, and never prints the password. See the [local start runbook](docs/LOCAL_START.md) for Vite/custom-port usage, proxy behavior, and the HTTPS option.

For the current isolated preview and the short recording flow, see [the video rehearsal card](docs/VIDEO_REHEARSAL.md).

To configure the separate live-career Compose mode or practice the local Kubernetes deployment, see [the Docker and Kubernetes guide](docs/DOCKER_KUBERNETES.md). The app containers receive only their explicit `ENTROPY_DOCKER_*` settings; the local-development values are not passed into them.
