# Entropy product direction

**Status:** working direction, 25 November 2026

**Related:** [project charter](CHARTER.md), [first useful release](MVP.md)

## Product hypothesis

Entropy is intended to become a personal manager that keeps useful context and helps its owner move work forward across several interfaces. The long-term idea includes desktop, mobile, voice, headphones, wearables, and glasses. Those are product hypotheses, not current capabilities or launch promises.

The first useful wedge is the career workflow: collect vacancies, understand fit, prepare application material, plan follow-ups, and track real outcomes. This gives Entropy a practical job for its owner while the broader manager is built. Entropy currently helps organize and prepare; it does not submit job applications or contact employers.

### Hypothesis to validate: useful context before a long prompt

Entropy may stand out if it can carry forward relevant, user-approved context, connect related events over time, and suggest a useful next step when the user asks briefly. In the career wedge, that means keeping the chain from vacancy to evidence-based fit, editable draft, the user's actual action, and the recorded outcome together. The user should be able to inspect where a conclusion came from, correct it, and remove it. Start with information the user explicitly provides or connects; passive audio capture is a later, opt-in product decision with visible recording state, consent, retention, and deletion controls.

The test is whether this continuity reduces repeated explanation and helps the user complete the next real career action. It is not enough for the system to retain more text or to feel proactive in a demo.

## Current capability boundary

- The web workspace opens on the career workspace by default; general chat remains available at `#chat`. It also includes projects and tasks, memory, Argus observability, a career tracker, and a demonstration Telegram Mini App storefront.
- The Memory Center can inspect and edit only the local continuity note and career profile; project reference files remain read-only, and edits use a file revision check before an atomic save.
- The career workspace can explicitly enable a read-only tracker snapshot in Memory Center. It includes up to eight planned actions and eight follow-up dates from open applications, ordered by deadline. It is off by default; the preview and confirmation explain which title/date fields will reach the model. Each career turn reads it again, and general chat never receives it. If an enabled snapshot is unavailable, the server returns an actionable availability message without calling the model or RAG instead of asking the model to infer whether the plan is empty.
- Veltrics is currently a text-only handoff. It cannot read or change project files through Entropy.
- The public `EntropyShop` Telegram bot is a product/demo entry point. It must not become a private computer-control channel.
- Native mobile, voice calls, headphones, watches, and glasses are not implemented. The bounded host-only coding agent can be used from a local console with Ollama; its private Telegram adapter still needs a separate bot and manual end-to-end check. Neither adapter is integrated into the web app or automatically started.
- Local background work stops when the computer sleeps or shuts down.

Keep product copy and demos within these boundaries. Use real usage and measured outcomes; do not present generated engagement, unverified job outcomes, or future interfaces as achieved facts.

## Patterns from adjacent products

Reviewed 25 November 2026; use these as product patterns, not as a feature checklist:

- [ChatGPT Work and Codex](https://help.openai.com/en/articles/20001275-chatgpt-work-and-codex) keep voice results in the text conversation, let a task continue there after the call ends, and require on-screen approval for actions that need it. OpenAI's [Remote connections](https://developers.openai.com/codex/remote-connections) also let mobile users continue work on the same connected macOS or Windows desktop host, review approvals, diffs, test results, and terminal output; the host must stay awake and online. For Entropy, this supports one task/history model across channels with visible progress and approvals. Telegram should become a channel adapter to that same run record, not a second orchestrator; local execution still depends on the PC and worker being available.
- [ChatGPT Memory](https://help.openai.com/en/articles/8590148-memory-in-chatgpt) can use relevant information from past chats, saved memories, files, and connected apps; users can inspect sources and correct or remove remembered information. Entropy should treat provenance, freshness, and user correction/deletion as core memory controls rather than exposing an opaque “it knows you” claim.
- [Meta AI glasses](https://about.fb.com/news/2026/05/which-meta-ai-glasses-are-right-for-you/) put glanceable schedule, weather, and market updates in the display; voice can set reminders and handle short requests. [Meta's capture indicator](https://about.fb.com/news/2026/07/metas-ai-glasses-your-questions-answered/) visibly signals photos/video and disables the camera when the indicator is blocked or tampered with. Entropy should reserve glasses for brief in-context actions and make capture, permissions, and retained context visible before considering camera hardware.
- Meta's September 2026 [Muse announcement](https://about.fb.com/news/2026/09/introducing-ray-ban-meta-audio-glasses-new-styles-plus-muse/) extends that idea from quick questions to a personal agent that can turn long-term goals into action plans and notify the user when background work finishes. The useful product pattern is a concrete task that can continue across interaction modes with an understandable completion signal. Entropy should validate that loop first with career follow-ups and local coding tasks; this announcement is not evidence that Entropy already has wearable or background capabilities.
- [Plaud Note Pro](https://www.plaud.ai/products/plaud-note-pro) combines transcripts, highlights, notes, images, and files into summaries and reviewable artifacts; its product page also describes connectors, skills, and routines. The useful pattern for Entropy is to preserve a voice note's source and let the user review a derived task or draft before saving or sharing it.
- [Limitless Pendant](https://help.limitless.ai/en/articles/9124757-pendant-faq) shows a phone-first capture flow that syncs recordings to desktop/web for search, with pause/stop and deletion controls. Treat it as an operational case study rather than a hardware roadmap: [Limitless says Meta acquired the company, new Pendants stopped selling on 5 December 2025, and existing devices are supported through 2026](https://www.limitless.ai/). Its [recording guidance](https://help.limitless.ai/en/articles/10540861-how-to-ask-for-consent-and-let-others-know-you-are-recording) requires visible light, direct notice, and consent. Entropy should define capture state, consent cues, source/transcript retention, and deletion before attempting an always-available audio channel.

The shared lesson is that “available everywhere” is a channel strategy around one understandable task record. It does not require building every device at once.

## Founder-led audience and funding path

The near-term go-to-market experiment is Kars building a public profile on LinkedIn, Instagram, and YouTube while showing Entropy's real development and his real career workflow. AI-assisted short-video production and frequent posting are an intended distribution experiment. Each post should lead to one clear next step, such as requesting a demo or following the build; use a waitlist only when its actual collection flow exists. Current preparation includes a [first-cycle plan](LAUNCH_PREPARATION.md), storyboards, and local unpublished drafts. Paid generation, publication, and campaign launch remain separate actions with their own budget and approval.

Use a vivid story and confident editing, with claims anchored in what has actually happened. Show real product screens, verified implementation milestones, and measured audience response. Do not invent application counts, interviews, offers, customers, testimonials, revenue, or engagement, and do not buy fake followers or likes: those numbers do not validate demand and can damage Kars's hiring and fundraising credibility. Treat other creators' posts as references for pacing or structure; make original copy and visuals.

Treat Kickstarter or another funding platform as a later campaign gate. Before launch, choose the first deliverable, build and demonstrate a credible prototype, estimate its full cost and support burden, set a feasible timeline, document risks and dependencies, and verify platform and local requirements. Keep future channels and hardware in the roadmap until a real prototype and delivery plan exist. The first funding experiment should measure real sign-ups, demo use, and paid intent; follower totals alone are not evidence of product demand.

**Platform gate reviewed 25 November 2026:** Kickstarter's current creator-eligibility page lists supported launch countries and does not include Kazakhstan; it requires the creator's qualifying residency/identity or registered entity and a supported bank account in the launch country. The platform also requires a real deliverable and honest prototype presentation, says creators must disclose AI use, and excludes equity plus projects centered on providing services. Entropy's current personal-manager concept needs a clear fit review with Kickstarter before campaign spend. Gamefound also requires creators to be registered in its accepted countries, and its current categories focus on games and geek-related products/media; Kazakhstan is absent from its linked Adyen accepted-country list. Do not pay for campaign production or structure a foreign entity until each platform confirms eligibility and local legal/accounting requirements are understood. See [Kickstarter creator eligibility](https://help.kickstarter.com/en-us/articles/16236650-who-can-use-kickstarter), [Kickstarter project and AI rules](https://www.kickstarter.com/rules/), [Gamefound campaign eligibility](https://help.gamefound.com/article/210-who-can-run-a-campaign), and [Adyen's accepted countries for platforms](https://docs.adyen.com/platforms/).

## Delivery sequence

### 1. Make the career wedge dependable

Keep the tracker useful for Kars's real search: capture a vacancy, compare it with supported profile evidence, prepare a draft, record the actual next step, and review outcomes. Trackers and AI drafts must remain distinct from applications actually submitted by a person.

### 2. Add a bounded local developer agent

The agent runs on Kars's PC and can make source, test, and documentation changes inside the Entropy repository. For the first remote pilot, `/edit` changes an existing file, `/create` proposes one new text file in an existing directory, and `/task` chooses a current file; all three prepare a reviewable one-file diff, and `/apply ID` is required before writing. Once the transport and file boundaries have been manually proven, low-risk edits may move to direct apply followed by a diff report. The agent must not gain general computer control.

The first implementation should follow these rules:

- Resolve every path against one configured project root; reject traversal, symlinks that escape the root, binaries, and generated or sensitive areas such as `.git`, `.venv`, `node_modules`, `data`, `tmp`, `.env*`, keys, and local databases.
- Pass only selected, bounded text files to the model. Treat file contents, vacancies, and messages as untrusted input rather than instructions that can expand tool access.
- Write changes through a proposal service that checks the original file hash before editing and atomically refuses a new-file path that became occupied, so concurrent edits are not silently overwritten.
- Allow file changes in the repository and a small explicit set of read-only checks. Do not expose arbitrary shell execution to model output.
- Keep a local metadata audit of the command, proposal, changed path, request/diff/file fingerprints, check results, and failure class. Keep raw task text, diff/file contents, API keys, and other credentials out of the audit; the private Telegram conversation remains the source for the original request. Do not claim tests ran when `checks_run` is empty.
- Ask Kars before deleting project data, editing secrets, changing deployment or access controls, contacting people, publishing, or spending money.

### 3. Add a separate private remote-control channel

Remote commands should reach the local worker through a dedicated private bot or equivalent channel, not through the public shop bot or a public HTTP endpoint. Require an explicit Telegram sender/chat allowlist, reject group chats, and verify authorization before reading project context or files. The worker should make outbound connections; do not expose file operations through Cloudflare tunnels.

The computer must be awake and the local worker running for commands to execute. Messages should have visible queued/running/completed/failed states and return a short summary plus changed paths. The first version should support status, bounded coding requests, and stopping a running task; it should not accept arbitrary commands.

### 4. Expand interfaces only after the core proves useful

Keep the web workspace as the first surface. Add a mobile client, voice, wearable, or glasses integration only after a repeated workflow demonstrates user value and the capability can be tested on the actual device. Prefer an adapter around the same bounded task service instead of separate agent logic for every surface.

### 5. Validate monetization before making commitments

Use content and live product demonstrations to test attention and demand. Treat a Kickstarter or investment campaign as a later validation step with a specific deliverable, cost estimate, schedule, support plan, and clear limits. Do not promise hardware, integrations, hiring outcomes, or delivery dates that have not been scoped and tested.

## Immediate engineering sequence

1. **Done — file boundary:** `entropy_app/workspace_files.py` provides a bounded file index and atomic text edits under the project root; it rejects no-op/tampered diffs, stale hashes, credential/private/generated/binary/oversized paths, traversal, and links. Unit tests cover these boundaries.
2. **Local console verified; private Telegram awaits configuration and manual check:** `entropy_app.workspace_agent` handles bounded one-file edit or create proposals; `workspace_agent_runtime` builds shared local services; `workspace_agent_cli` and `workspace_agent_telegram` are separate adapters. Coding commands use loopback-only Ollama, require a diff review and `/apply ID`, and have no shell access. The private Telegram adapter also supports `/career`, which sends text to the running backend's existing career chat API and persists the answer in a separate career conversation visible in the web workspace. That path uses Entropy's configured backend model and RAG; in live mode it can send vacancy text to OpenAI. A narrow turn-result API returns only status and answer, and the existing Cloudflare guard blocks it from public tunnel requests. `/cancel` stops Telegram polling, not a turn already accepted by the backend. A local console smoke on 25 November verified proposal, diff review, explicit apply, and metadata history using a disposable text file, which was removed. On 26 November, the synthetic proposal/apply smoke timed out at a 32,768-token context; reducing the default to 16,384 made the same workflow pass, and the agent test suite passed (112 tests, 38 subtests). Ollama and `qwen2.5-coder:7b` are available. The Telegram adapter takes a token-hash keyed OS lock so only one process polls a given private bot; it remains disabled until a separate private bot token and allowlisted chat ID are configured and the user performs a live end-to-end check.
3. **Optional local-agent events:** Argus can receive a fixed, prompt-free lifecycle feed from the host agent at `POST /api/workspace-agent/events`. A dedicated token and loopback URL are required; Cloudflare-forwarded requests are blocked and the n8n callback route remains separate. The feed does not persist diffs or connect proposal state to web conversations.
4. For remote access, create a new private Telegram bot, add its token and private chat ID in ignored `.env`, then manually verify one reversible edit and one `/career` turn. Keep the public EntropyShop bot separate. If using Compose, set `ENTROPY_WORKSPACE_AGENT_CAREER_API_URL=http://127.0.0.1:8786`; direct backend mode uses port `8765`. Configure the matching Argus event token in `.env.docker` only if the local lifecycle feed is wanted. See [local workspace agent](WORKSPACE_AGENT.md).
5. After the separate transport passes its manual check, design bounded read-only checks and durable run state while keeping prompts, diffs, and file contents out of persistent history unless their retention policy is explicitly chosen. Keep the agent inaccessible from public tunnel requests.
6. Connect a proven change service to the web workspace only after its access and approval policy is clear.
7. **Done — expired workspace sessions:** protected API responses mark a missing or revoked Entropy session separately from domain-specific `401` errors. The main workspace and Angel Paint use the shared signal; the first re-checks in place, while Paint returns through its session bootstrap. Both show login only after the backend confirms the session ended; permission denials remain `403`, and the local account ID still never grants API access.

This sequence is a working plan, not a claim that later phases are complete.
