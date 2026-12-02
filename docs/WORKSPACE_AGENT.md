# Local workspace agent

## Current status

`entropy_app.workspace_agent` owns proposal state, review, audit, and confirmed file writes. `entropy_app.workspace_agent_composer` sends bounded requests to loopback Ollama and validates structured model output; shared safe errors live in `entropy_app.workspace_agent_errors`. `entropy_app.workspace_agent_runtime` composes the model, file, and audit services. `entropy_app.workspace_agent_cli` and `entropy_app.workspace_agent_telegram` are separate adapters around that workflow. The local console is available without Telegram credentials. Telegram remains a separate opt-in host process; it is not the public `EntropyShop` bot and opens no local or public listener.

**Local verification, 25 November 2026:** Ollama responded and `qwen2.5-coder:7b` was installed. The console proposed a one-line file creation, showed the diff, applied it after `/apply ID`, and `/history` reported the result as applied. The synthetic file was then removed. `--check-config` reports that the Telegram adapter remains disabled and its separate private bot token is not configured. No Telegram request was sent.

**Synthetic model smoke, 25 November 2026:** `scripts/run_workspace_agent.ps1 -SmokeModel` exercised the installed model through one real edit request, validated the expected before/after markers, and applied the proposal to a temporary `smoke.py`. The process removed the temporary workspace and its metadata audit afterward. No project file, Telegram endpoint, OpenAI API, or shell command was used.

**Context-size regression and recheck, 26 November 2026:** the same synthetic flow exceeded its 90-second request timeout with 32,768 context tokens. It passed at 4,096 and 16,384, so 16,384 is now the default and 32,768 remains an explicit option. Seven workspace-agent test modules passed (112 tests and 38 subtests), Ruff passed, and the default `-SmokeModel` run completed. The smoke used only a temporary workspace; no repository files or Telegram endpoints were touched. The private adapter remains disabled until its separate bot token and allowlisted chat ID are set and manually verified.

**Optional Argus activity feed:** when explicitly configured, the host agent posts fixed lifecycle events to `POST /api/workspace-agent/events` using `ENTROPY_WORKSPACE_AGENT_EVENT_TOKEN`, separate from the n8n callback secret. Startup and the endpoint reject reuse of the n8n, RAG, public-bot, or private-bot token. Its URL must be an exact loopback endpoint. The private API guard rejects Cloudflare-forwarded requests; the handler accepts only an allowlisted event type, command, UUID correlation ID, and SHA-256 event ID. It builds the displayed detail itself, so prompts, model summaries, file paths, diffs, and file contents are not accepted. Reporting is best-effort and cannot block a local edit. With either setting empty the reporter is disabled; this feed does not make proposals durable or merge local-agent runs into the web conversation history.

The worker, file writes, and model inference run on Kars's PC through a direct loopback-only Ollama endpoint. The local request bypasses system proxy settings and rejects redirects, so a configured `HTTP_PROXY`/`HTTPS_PROXY` cannot route source text away from `127.0.0.1`. The selected source file is not sent to OpenAI. The console keeps commands and diffs in the local terminal; Telegram carries them remotely when Kars asks to inspect them.

It can propose an edit to an existing file or create **one text file at a time**. Use `/edit path/to/file` to name an existing file, `/create path/to/new_file` to name a new file inside an existing directory, or `/task describe the change` to let the model choose one path from the first 200 allowed file names. `/task` makes two local Ollama requests: one receives the task and path list; the second receives only the selected file (up to 64 KB) and proposes at most 20 exact-text replacements. Entropy applies those replacements to its local snapshot and rejects missing, repeated, or overlapping context before showing the resulting diff. `/create` sends only the requested path and description to the local model, then returns a diff against an empty file. It cannot overwrite existing files or create directories. `/history` shows only the latest proposal metadata (time, command, relative path, outcome); it does not store the task, diff, or file contents. The agent cannot run shell commands, tests, Git operations, delete files, browse the internet, or publish anything. A Telegram request first produces a short-lived diff; `/apply ID` is a separate confirmation. A pending diff lives in process memory for 15 minutes and is lost if the agent stops.

`/status` confirms that the process answers and whether this private chat has a pending diff; it does not read the workspace or call the model. While a Telegram task runs, it reports that task's state and elapsed time. Metadata-only audit events are appended to the ignored local file `data/workspace_agent_audit.jsonl`; they link the command, relative path, proposal ID, request/diff/file hashes, and outcome without storing raw task text, diff contents, file contents, or credentials. An `apply_started` event is persisted before a file write; if it cannot be recorded, the write is refused. A final audit write failure after a successful filesystem change is reported in the originating adapter. Telegram still needs a separate bot and a manual end-to-end check.

## Use the career chat from the same private Telegram bot

The private bot can also continue a career conversation without granting that workflow access to project files. Plain text goes to the career conversation; you can also use `/career` explicitly:

```text
Backend-разработчик. Требования: Python, FastAPI, PostgreSQL. Разбери вакансию по моему профилю.
```

The adapter submits the message to the local backend's existing `POST /api/chat` route with the `career` workspace. The backend uses the same career model/RAG configuration and persists the turn in a Telegram-specific career conversation; that conversation appears in Entropy's web workspace. A small private API route returns only the selected turn's status and final reply, rather than downloading the full conversation history. Cloudflare-forwarded requests to this and other private API routes remain blocked.

The career path and local coding path have different data boundaries: coding requests use loopback Ollama and read only explicitly selected project text files; `/career` sends the question or vacancy to the local Entropy backend, which uses the model configured for Entropy. In live mode that can send the career text to OpenAI. The career command cannot read or change project files. Telegram messages must be text; attachments are not supported.

The host adapter defaults to `http://127.0.0.1:8765`, for a directly run local backend. When the backend runs in Docker Compose, point `ENTROPY_WORKSPACE_AGENT_CAREER_API_URL` to the Compose host port, normally `http://127.0.0.1:8786`. The URL is restricted to plain HTTP on loopback; redirects and system proxies are disabled. The request ID is derived from the authorized chat/update IDs, so Telegram retries do not create a second career turn.

`/cancel` stops waiting for the career reply in Telegram. The already accepted backend turn continues and may finish in the web conversation; use `/status` and check the web workspace instead of resending the same vacancy. The Telegram poller allows one active request at a time across its career and coding commands.

## Run locally without Telegram

Use the local console as the first hands-on workflow. Start Ollama, then run from PowerShell:

```powershell
.\scripts\run_workspace_agent.ps1 -Local
```

The launcher checks that the configured Ollama model is installed, then opens a prompt. Use `/help`, `/files`, `/status`, or `/task describe the change`. For a task that needs several lines, enter `/task`, type the description, and finish with a line containing only `.`. `/edit` and `/create` ask for a path and multiline description in the same way. Review a proposal with `/diff`; only `/apply ID` writes it. `/discard` abandons it. `/exit` is blocked until the pending proposal is applied or discarded. The proposal lasts only for the current process (up to 15 minutes). If the terminal closes unexpectedly, no proposal is applied and the in-memory diff is lost.

Local console mode uses the same excluded-path rules, local Ollama, and audit log as Telegram mode. It does not need the Telegram enable flag, bot token, chat ID, or an HTTP port. This is a host-local development tool, not a remote feature of the web app. It still cannot run shell commands, tests, Git operations, or arbitrary tools.

## Design comparison

OpenAI describes Remote as a phone-side control plane while code continues to run on a connected desktop host; the user can choose a workspace, steer or queue work, approve actions, and inspect changes. The PC must remain available. This informs Entropy's long-term cross-device direction, but is a ChatGPT/Codex capability rather than an Entropy integration. Entropy currently has a local console plus an independent Telegram adapter, not a shared mobile task history. See [OpenAI's remote engineering guide](https://developers.openai.com/blog/mastering-codex-remote-for-engineering).

Cursor's local Agent can edit multiple files and run terminal commands; its security docs say those writes may save immediately and terminal approvals are a separate control. Its run modes combine allowlists, sandboxing, and classifier review, while Cursor warns the classifier can make mistakes and is not a security boundary. Entropy therefore enforces path and write limits in code, independent of model judgment, and keeps shell access out of the host adapters. See [Cursor Agent Security](https://prod.cursor.com/docs/agent/security) and [Run Modes](https://cursor.com/docs/agent/security/run-modes).

GitHub Copilot's code-review flow presents proposed changes for a person to inspect, and its guidance says agent output still deserves a thorough review. Entropy uses the same review-before-acceptance pattern in a smaller local workflow: show a unified diff, require `/apply ID`, then leave tests and Git operations to the developer. A later phase can add a fixed set of read-only checks and include their results beside the diff; it must not let model output construct arbitrary commands. See [Review Copilot output](https://docs.github.com/en/copilot/how-tos/copilot-on-github/use-copilot-agents/review-copilot-output).

## Before first use

1. Keep `ENTROPY_WORKSPACE_AGENT_ENABLED=0` while setting up. You can run the local preflight before creating a bot; it will report that the agent is disabled and the private bot token is not configured.
2. Create a **new Telegram bot** with BotFather. Do not reuse the public EntropyShop bot token. Add only its token to `.env`, leave `ENTROPY_WORKSPACE_AGENT_ALLOWED_CHAT_IDS` blank, and run the preflight again:

   ```powershell
   .\scripts\run_workspace_agent.ps1 -CheckConfig
   ```

   It validates local settings without contacting Telegram or printing secrets. With a token set it reports that the configuration is structurally valid and the agent remains disabled; without a token it reports that setup is incomplete and the agent remains disabled. It cannot verify that a token works.
3. When ready to obtain your chat ID, temporarily set `ENTROPY_WORKSPACE_AGENT_ENABLED=1` and start the agent. Send `/id` in a private chat with the new bot, copy the numeric ID, then stop the process. With an empty allowlist, `/id` is the only accepted command; the model is not called.
4. Install Ollama on the PC, start its local service, and download a model. The example configuration uses `qwen2.5-coder:7b` (about 4.7 GB). If that model does not fit your available memory, choose `qwen2.5-coder:3b` in `.env` instead:

   ```powershell
   ollama pull qwen2.5-coder:7b
   ```

   Set `ENTROPY_WORKSPACE_AGENT_OLLAMA_URL=http://127.0.0.1:11434` and the exact installed tag in `.env`. The endpoint is restricted in code to loopback. Verify reachability and the selected tag without starting Telegram or sending project files:

   ```powershell
   .\scripts\run_workspace_agent.ps1 -CheckModel
   ```

   This model check bypasses system proxies, rejects redirects, and reads only Ollama's installed-model list. `-CheckConfig` remains fully offline.

   To verify an actual inference and the proposal/apply path without touching the repository, run the synthetic smoke:

   ```powershell
   .\scripts\run_workspace_agent.ps1 -SmokeModel
   ```

   This sends one synthetic Python line and request to the configured loopback Ollama model. It prepares a diff, checks that the expected marker changes, applies it only inside an operating-system temporary directory, then removes that directory. It does not contact Telegram, read project files, use OpenAI, or execute shell commands. Run this before configuring the private bot to distinguish “model installed” from “model can complete the local edit workflow.”

   Ollama's default context is 4096 tokens. The workspace agent sends `num_ctx` with each chat request; the recommended default is 16384, within Qwen2.5 Coder's advertised 32K limit. Valid values are 4096–32768. Larger contexts use more GPU/RAM and may exceed the agent's 90-second request timeout on a local PC. On the current machine, the synthetic proposal/apply smoke timed out at the 32768 default and passed at both 4096 and 16384; choose 32768 only if larger files need it and `-SmokeModel` completes reliably. See Ollama's [API options](https://github.com/ollama/ollama/blob/main/docs/openapi.yaml) and [Qwen2.5 Coder model page](https://ollama.com/library/qwen2.5-coder:7b).
5. Add your private chat ID to the ignored `.env` file. No OpenAI key is required for the workspace agent. Run `-CheckConfig` again; the active mode and allowlist count should appear, but the Telegram token and local model still have not been live-tested.
6. If you want the private Telegram adapter, start it from the repository root (the script resolves its own root path and uses the project virtualenv). Keep `ENTROPY_WORKSPACE_AGENT_ENABLED=0` when you do not want that worker running. The local console above remains available independently.

   The launcher checks that the configured local Ollama model is installed before it starts Telegram polling. If the check fails, the bot process is not started; start Ollama or correct the model tag, then retry.

   ```powershell
   .\scripts\run_workspace_agent.ps1
   ```

   The equivalent direct command from the repository root is `.\.venv\Scripts\python.exe -m entropy_app.workspace_agent_telegram`. Press `Ctrl+C` to stop the process.

7. In the private chat, use `/status`, `/help`, and `/files`. To let the local model select a file:

   ```text
   /task Fix the message draft not saving after I switch applications.
   ```

   Or name a specific file to skip the selection request:

   ```text
   /edit docs/PRODUCT_DIRECTION.md
   Clarify the next delivery step for the mobile client.
   ```

   To propose a new file in a directory that already exists:

   ```text
   /create src/generated_helper.py
   Add a small typed helper for parsing the product version.
   ```

   Inspect `/diff`, then send `/apply ID` to write it or `/discard` to cancel. An edit checks that the original file is unchanged; a new file is published atomically and only if its path is still unused.

   To continue the shared career workflow, send a normal text message or `/career` followed by a vacancy or question. The local Entropy backend must be running; in Compose mode, set `ENTROPY_WORKSPACE_AGENT_CAREER_API_URL=http://127.0.0.1:8786` in the ignored root `.env` before starting the private bot. See [career chat from Telegram](#use-the-career-chat-from-the-same-private-telegram-bot) for data and cancellation boundaries.

## Access and data boundaries

- Use the separate bot only in a private chat. Group messages and non-allowlisted senders are ignored. `/id` is the only command accepted before allowlisting and returns the caller's own private chat ID.
- The process refuses to start if its configured bot token equals `TELEGRAM_BOT_TOKEN`. It never reads or uses `OPENAI_API_KEY` for workspace edits.
- The Telegram poller takes a local OS file lock derived from a one-way hash of its private bot token. A second process using that same bot fails at startup instead of competing for `getUpdates`; the lock file contains no bot token and is released when the process exits.
- `WorkspaceFileService` blocks `.env*`, local databases, generated files, `.git`, `.idea`, `.venv`, `node_modules`, `data`, `tmp`, `docs/social`, and other excluded paths. It accepts a bounded set of UTF-8 text files under this repository and rejects traversal, symlinks, junctions, and files with multiple hard links. The agent also refuses selected files over 64 KB and heuristically detects common OpenAI, Anthropic, GitHub, GitLab, AWS, Google, Telegram, Slack, SendGrid, JWT, database-URL, and private-key forms in source and generated text. This is a best-effort safeguard, not a complete secret scanner; keep credentials out of source files.
- `/task` sends up to 200 relative file names and the request to the local Ollama endpoint for target selection. The second request sends the full contents of the selected file to that same loopback endpoint. The model URL rejects non-loopback hosts. `/edit` skips the path-selection request; `/create` sends its requested path and description, but no existing repository file contents. The `/diff` response contains changed source lines and is sent through Telegram so Kars can review it; do not use this channel if the diff itself must stay exclusively on the PC.
- Diff preparation does not write. Applying rechecks the SHA-256 snapshot and performs an atomic replacement. If another editor changed the file, the proposal is discarded instead of overwriting that edit.
- The proposal is held only in memory and expires after 15 minutes. A process restart discards it.
- A bounded process-memory cache reuses replies for duplicate Telegram updates, avoiding repeated model calls while the process remains alive. It is not persistent across restarts.
- The ignored `data/workspace_agent_audit.jsonl` stores metadata for prepared diffs, apply intent, applied changes, explicit discards, conflicts, and failures. Each record includes command, path when validated, proposal ID, SHA-256 fingerprints, outcome, and an empty `checks_run` list because the agent does not launch tests. The request and diff bodies stay out of the audit. The append-only file is local and is not a tamper-proof security log.
- The Telegram update offset is atomically checkpointed to the ignored local file `data/workspace_agent_state.json` after each update is dispatched. On restart, the next long-poll request resumes from that offset instead of replaying updates already checkpointed. The offset expires after seven days of inactivity because Telegram may then choose a random update ID; an expired checkpoint starts polling without an offset. The pending proposal, reply cache, and task are still in memory; a crash before an update is checkpointed can replay that update, so this is not exactly-once execution.
- If you want local-agent lifecycle events in Argus, set `ENTROPY_WORKSPACE_AGENT_EVENT_URL` and `ENTROPY_WORKSPACE_AGENT_EVENT_TOKEN` in the ignored root `.env`. Generate a separate key with `python -c "import secrets; print(secrets.token_urlsafe(32))"`. For the default Compose stack, use `http://127.0.0.1:8786/api/workspace-agent/events` and put the exact same generated token in `.env.docker` as `ENTROPY_DOCKER_WORKSPACE_AGENT_EVENT_TOKEN`; for a host backend, use its loopback port (normally `8765`). Keep this token separate from `ENTROPY_N8N_EVENT_TOKEN`. With Compose, the host agent reads the root `.env` while the backend container receives the explicit copy from `.env.docker`.
- A single background worker handles one `/task`, `/edit`, or `/create` at a time while Telegram polling continues. Another edit request is rejected as busy. The bot sends a running acknowledgement and then a completed, failed, or canceled result.
- `/cancel` requests cooperative cancellation. It cannot interrupt an Ollama HTTP request already in progress (up to the configured request timeout); once that request returns, the agent discards its result and any diff created by that task. It does not apply files. An older pending diff is preserved.
- Logs do not include prompts, file contents, credentials, or Telegram URLs. Ollama and Telegram errors are summarized without printing tokens.
- The existing public bot, backend endpoints, Cloudflare tunnel, and Docker container do not gain file-system access from this worker.

## Operational limits and next work

- In-flight task state and pending diffs exist only in process memory. A restart cancels an in-flight task and loses its pending proposal. The append-only audit supports `/history` with metadata only; there is no durable queue, restored diff, or stored task/result content.
- It edits or creates one file per request. It does not execute tests or a build, so run checks locally after applying.
- There is no retry queue or mobile/web approval view yet.
- The optional local Argus feed uses a separate endpoint and credential; do not reuse `POST /api/observability/events`, which remains the n8n callback route. It is disabled until both loopback URL and a separate token are configured. Argus stores only fixed lifecycle labels and correlation IDs; the local JSONL audit remains the source for proposal paths and hashes. The feed does not include raw requests, changed file names, diffs, file contents, or credentials.
- Offline adapter regression tests in `tests/test_workspace_agent_telegram.py` cover group rejection, allowlist behavior, the pre-allowlist `/id` response, duplicate update reuse, per-chat cancellation, and persisted update offsets. They mock Telegram transport and do not verify a real bot token or actual message delivery.
- Before treating it as dependable, manually verify one reversible edit, stale-file conflict handling, `/status`, cooperative `/cancel`, process restart, and secret redaction using a disposable text file; real Telegram delivery still needs the separate private bot credential and an end-to-end check.
