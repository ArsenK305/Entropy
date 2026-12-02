# Angel Paint

Angel Paint is Entropy's first module designed for separate user accounts. It embeds the MIT-licensed `paint-board` editor in its own Vite build, with an Entropy-themed shell, a short illustrated loading sequence, template picker, and dark/rose themes. The source and upstream license are kept in `frontend/modules/angel-paint/`.

## Current behavior

- The module is served at `/angel-paint/app/` and links back to the Entropy workspace. The main Entropy frontend also checks the signed-in session and provides its own login screen; ordinary accounts are redirected to their enabled module.
- The editor canvas is code-split from the login shell and loads only after an authenticated user opens the workshop. A matching white loading panel fills the canvas space while those editor chunks load.
- The standard shape palette uses only its needed icon imports. The complete Lucide registry stays in one lazy chunk and is requested only when custom icons need it or a graph icon is drawn.
- Nginx compresses static text assets with gzip; the 838 KB Lucide registry was served as a 156 KB gzip response in the local Compose check.
- The optional Transformers.js WebAssembly runtime is also gzip-compressed and content-hash cached. Its 26.86 MB local file transferred as 6.81 MB in a real Compose GET; the build check requires a hashed name and caps all optional WASM at 30 MB. This runtime remains a lazy AI-tool dependency.
- HTML entry documents use `Cache-Control: no-store`; content-hashed JS/CSS/WASM bundles use a one-year immutable cache. Local HTTP checks cover both policies, so browsers check the shell on each visit while safely reusing unchanged bundles.
- The intro reveal takes about 2.1 seconds after its local artwork loads. When the system asks to reduce motion, it skips both the radial reveal and the completion pause, then enters the editor immediately.
- A new workspace opens on a clean white sheet. The stage supplies the white default while Fabric stays transparent, so selected color, image, and camera layers remain visible underneath. The random artwork in the entrance animation is independent from the selected template; choose a contour from the picker when you want one, or choose “Пустой лист”. Returning to a blank sheet removes only a recognized built-in template outline and preserves the user's drawn objects.
- Built-in outlines are fitted to the canvas again after a viewport resize or device rotation. The tool and action panels follow the selected dark/rose theme; both start collapsed on narrow screens so the canvas is immediately visible, and tool labels wrap inside the panel. Short mobile landscape screens use a compact header and a larger canvas area; the login card can scroll when vertical space is limited.
- Editor keyboard shortcuts pause while a modal dialog is open. Dialogs trap focus, skip hidden/inert controls such as the file input behind the upload button, and restore focus to the control that opened them.
- The editor help is translated into Russian, including feature descriptions and keyboard shortcuts. Russian and English can be selected from the language menu; its tabs support arrow-key navigation, and closing the dialog restores focus to its opener.
- All editor translation keys are checked against English so Russian mode does not silently fall back to English. This covers template selection, export controls, image-download settings, batch-download status, and common loading/error messages.
- Camera settings open from a keyboard-accessible button and close on Escape or an outside click. The camera remains off until the user explicitly enables it. Zoom reset is also a labelled button, and the small-screen hint stays clear of the tool controls.
- Editor settings for camera, image filters, fonts, upload, selection, and layer order have labelled controls and Russian text. Background-image upload and removal are separate actions; the background-color drawer opens on selection and closes cleanly through its overlay. Background color, image, and camera layers follow the same back-to-front order in the editor and exported image.
- In image segmentation, the point-type choices are keyboard-accessible buttons. Focus the image area to reveal a cursor; move it with the arrow keys (5% steps, or 1% with Shift), then press Enter or Space to add a point. Pointer clicks still place points at the selected location. English and Russian announce the controls to assistive technology.
- Four bundled drawing templates are available in color and outline form under `frontend/public/angel-paint/drawings/`; the intro animation, rotating preview, and template picker use the same catalog.
- The supplied `her.png` and `her-outline.png` source files are retained unchanged. The catalog uses transparent display-ready derivatives so the portrait and line art sit cleanly on the page and white drawing sheet.
- The AI background-removal and segmentation tools load Transformers.js only when used: opening a normal image preview does not download the model, and background removal starts loading only after the user requests it. The segmentation model loads when its tool is opened. Their runtime includes a 26 MB WASM asset, and model weights are downloaded from Hugging Face on first use; drawing, saving, and JPEG export do not need those downloads. WebGPU is required for inference. Image processing and insertion into the canvas or background layer are awaited before a dialog closes; failures stay visible and can be retried. Background-removal inference errors have a distinct status from model-load errors. Temporary object URLs are always released after cropping.
- Board files, imported image data, editor settings, thumbnails, and theme are stored in the browser's IndexedDB/local storage. The session is fetched once before editor modules load, with a 12-second timeout, and its API contract header is checked before the response is accepted. The account scope is set before stores initialize. Keys are separated by signed-in account ID; if localStorage is blocked, the in-memory scope prevents fallback to a shared account namespace. Entropy and Paint share an account ID hint: login, logout, password change, or a confirmed session result updates it, and other tabs reload when it changes. A failed session request keeps the last hint because a network error alone does not mean logout. This browser key only chooses the local Paint storage namespace; the backend session and permissions remain the authorization boundary. When an administrator changes a user's module grants, all of that user's sessions are revoked in the same database transaction; they must sign in again, and Angel Paint remains unavailable when its grant was removed.
- The editor's download action saves the current drawing as a JPEG with a white background. Batch archive downloads remain editable JSON backups. Local browser storage is not server backup: another browser/device will not have the same drawings, and clearing site data removes them. Export important work to a file.
- Removing a drawing commits the updated file list before cleaning up its old IndexedDB blob. If saving the list fails, the previous saved list can still load the drawing data.
- Imported board files are limited to 25 MiB before the browser reads or parses them, with a translated size-specific error. This bounds memory use for accidental or hostile oversized imports.
- Local images are limited to 25 MiB before `FileReader` runs, whether they are selected for the canvas/background, dropped onto the board, or pasted from the clipboard. Oversized files are skipped and reported in the selected editor language. Files that the browser cannot decode are rejected before insertion; failed local reads show an error and allow selecting the same file again.
- Imported board metadata is normalized to the editor's canvas-size (10–100%), zoom (0.3–5), and opacity (0–1) ranges. Unsupported viewport transforms are discarded, the selected palette entry is checked, and malformed, over-5,000-object, over-100-level group/clipPath, or over-500,000-value JSON trees are rejected before Fabric loads them. Image-object `src` values must be non-empty embedded raster data URLs. Pattern `source` and `backgroundImage` may be empty or null when optional; any provided image must be an embedded raster data URL. Remote URLs, local file paths, SVG data URLs, and malformed object/number source values are rejected before Fabric can issue a request or throw while interpreting them. Legacy `backgroundImage` objects remain supported when their nested source is safe.
- Fabric.js is pinned to the patched 7.4.0 release. The build guard remains as defense in depth against reintroducing the unsafe SVG-serialization path, and the imported board JSON continues to be validated before Fabric deserializes it.
- The workshop header reports the IndexedDB state: loading saved drawings, saving changes, autosave ready, or a storage error. The status reflects overlapping writes instead of presenting a permanent success label.
- Account passwords are scrypt-hashed; sessions are opaque database tokens carried in an `HttpOnly`, `SameSite=Strict` cookie. Login is rate limited, and same-origin writes are checked.
- An administrator can create an account and grant or revoke the Angel Paint module from the workspace profile menu. The form clears the password after submission and only offers the module that is released for isolated accounts. An account without the module sees an access message before the editor loads.
- Ordinary accounts can currently receive only the `Angel Paint` skill. Legacy Chat, Career, tasks, Argus, and memory records are shared in the current data model, so they stay admin-only until user ownership and data separation are implemented.

## Local development

From the project root, run the usual Entropy services. With direct Vite/Python mode, `frontend`'s `predev` script builds the module into `frontend/public/angel-paint/app/`; the root React app exposes an iframe route for it. The standalone module can also be developed separately:

```powershell
Set-Location 'D:\Gam3s\Projects\Entropy\frontend'
npm.cmd --workspace modules/angel-paint run dev -- --host 127.0.0.1
```

The module dev server uses port `5175`. It calls the Entropy API on the same origin, so the fully integrated login flow should be checked through the root frontend/backend rather than treating the standalone Vite server as a deployment.

From the project root, `npm --prefix frontend run build` typechecks and tests Angel Paint, builds the module and main frontend, then verifies the generated module index, referenced JavaScript/CSS bundles, and every color/outline file copied into `frontend/dist`. `powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\check_demo.ps1` smoke-checks the integrated live entry page, its referenced assets, and the drawing catalog. The checker does not sign in, so it skips private API checks when authentication is enabled.

## Create an administrator and enable login

For direct single-user local development, `ENTROPY_AUTH_ENABLED=0` keeps the trusted workflow unchanged. To require login in the Docker preview, set `ENTROPY_DOCKER_AUTH_ENABLED=1` in the ignored `.env`; keep `ENTROPY_DOCKER_AUTH_COOKIE_SECURE=0` for local HTTP. Logins can use a 3–32 character username or an email address up to 32 characters.

In the project root `.env` (read by Docker Compose), set the two local values and start the services. Local HTTP needs an insecure cookie; switch it to `1` only behind HTTPS:

```powershell
ENTROPY_DOCKER_AUTH_ENABLED=1
ENTROPY_DOCKER_AUTH_COOKIE_SECURE=0
docker compose up -d --build backend frontend
docker compose exec -it backend python -m entropy_app.users create-admin
```

The backend applies database migrations when it starts. The CLI creates only the first administrator and prompts for a username and password; use a unique password of at least 10 characters. Open `/angel-paint/app/` and sign in. The administrator can create ordinary accounts from the user icon; assign them only the Angel Paint skill until other modules have per-user data separation. Email addresses can be used as login names (maximum 32 characters); no email is sent and there is no email verification flow.

If an account password is forgotten, run `docker compose exec -it backend python -m entropy_app.users reset-password` for the same Compose project/database. If that stack was started with `--env-file` or `--project-name`, pass the same options before `exec`; otherwise the command could select another local database. For direct Python, run `& .\.venv\Scripts\python.exe -m entropy_app.users reset-password` with the same `.env` as the backend. The command prompts twice without echoing the password, updates the selected active account, and revokes all of its existing browser sessions in the same database transaction.

An authenticated account can also change its own password from the account controls in Entropy or Angel Paint. The endpoint requires the current password and changes only the signed-in account; it does not accept an account ID from the browser. A successful change revokes every active session for that account, including the current one, and returns to the login screen. Repeated incorrect current-password attempts share the login rate limit. Use the CLI reset only when the account holder cannot sign in.

For direct Python development, use `ENTROPY_AUTH_ENABLED` and `ENTROPY_AUTH_COOKIE_SECURE` instead of the Docker-prefixed variables. Session length is configured by `ENTROPY_AUTH_SESSION_HOURS` (1–720, default 168).

## Editor security and compatibility

Angel Paint now uses Fabric.js 7.4.0 and `@erase2d/fabric` 1.2.3. Fabric 7.4.0 fixes the [high-severity SVG serialization advisory](https://github.com/advisories/GHSA-hfvx-25r5-qc3w) and the [gradient color-stop escaping advisory](https://github.com/advisories/GHSA-w22m-hvvm-xmwx). On 26 November 2026, `npm audit --audit-level=high` reported zero vulnerabilities for the frontend dependency tree.

The migration adapts Fabric's module exports, Promise-based loading, canvas disposal, pointer and geometry APIs, and extracted eraser. Legacy Fabric 5 eraser data is converted to clipping paths when boards or thumbnails load. The existing SVG build guard remains as defense in depth: current UI exports JPEG or editable JSON, and application code must not reintroduce Fabric's unsafe SVG serialization path. The official [Fabric upgrade guide](https://www.fabricjs.com/docs/upgrading/upgrading-to-fabric-60/) documents the breaking API changes behind this migration.

The complete `npm run build` pipeline passed after the migration: Angel Paint typecheck, 308 module tests, workspace interaction and accessibility checks, feature regressions, both production builds, the SVG guard, and the asset/bundle guard. Headless Chrome used a synthetic in-memory session and blocked every other `/api/*` route. It verified the blank sheet, both themes, all five gallery choices, selection and clearing, JPEG export (`image/jpeg`, `FFD8FF`, `paint-board.jpg`), and a cold 390×844 layout with no horizontal overflow. A synthetic drawing saved by Fabric 5.5.2 loaded in Fabric 7, accepted another stroke, saved with board version `7.4.0`, and retained both strokes after reload. A separate UI smoke drew and then erased a stroke; the visible ink count returned from 88 pixels to zero and persistence reported saved. Three focused unit tests cover nested legacy eraser conversion, coexistence with a pre-existing clip path, and no-op behavior.

These checks use synthetic data and do not cover every historical custom object, imported image, or real Fabric 5 eraser board. Before relying on old artwork, run the migration against representative saved boards and compare their appearance. The dependency advisory gate is cleared for the current local build; public deployment is still pending HTTPS, account setup, server and backup rehearsal, and a real-domain smoke test.
The Fabric-callsite audit in the current editor found no other callback-style `loadFromJSON` use. Image and SVG loaders use Promise chaining or `await`; canvas disposal call sites await the Promise or handle rejection.

**Earlier isolated-trial static delivery smoke, 26 November 2026:** Vite Preview served the rebuilt trial on loopback. `/` and `/angel-paint/app/` both returned HTTP 200, and all six JavaScript/CSS assets referenced directly by their HTML entries returned HTTP 200. This checks static delivery only; the separate UI regression is documented below.

**Earlier main Compose browser check, 26 November 2026:** headless Chrome opened `http://127.0.0.1:5187/angel-paint/app/` with an isolated browser profile. A synthetic authenticated session was intercepted in-browser; every other `/api/*` request was blocked. The app showed a blank sheet and tools, then opened the contour picker with four templates including the `her` portrait. Selecting and clearing the portrait changed the canvas ink count from 36,783 to zero. A synthetic brush stroke remained after reload, and JPEG export produced a valid 1,593-byte file. No browser runtime errors occurred. This predates the Fabric 7.4 migration; it did not use a real account or exercise server-side board persistence.

**Intro progress indicator fix, 26 November 2026:** the outline and color reveal advanced over time, but Chrome showed a fully filled progress bar from the first frame. The bar's CSS custom property was attached to a sibling element and therefore did not inherit. It now lives on the shared intro container, with regression coverage for the rendered variable and CSS transform. The updated module passes typecheck and all 289 tests; a fresh frontend image was built through the full `npm run build` pipeline and only the local frontend Compose service was recreated. Chrome confirmed the progress bar's computed scale matched the drawing reveal at about 24%, then completed the existing blank-sheet, portrait selection/clear, drawing, reload, and JPEG flow with only synthetic session requests.

**Mobile browser check, 26 November 2026:** Chrome emulated a 390×844 viewport against the rebuilt local Compose frontend with only a synthetic session; every other API route remained blocked. The document and body stayed exactly 390 px wide. The tool and action panels collapsed to labeled controls, and expanding the action panel exposed JPEG export. The portrait contour, blank sheet, brush, reload restoration, and JPEG download all passed without browser errors. This checks responsive layout and mouse-driven interactions in a mobile viewport, not a physical touchscreen device.

**Nginx response, cache, and CSP headers, 27 November 2026:** root HTML and Angel Paint HTML receive separate Content Security Policies. The root policy allows the same-origin app, Telegram's WebApp script, and Google Fonts. Angel Paint additionally allows WebAssembly compilation via `wasm-unsafe-eval` and model downloads from Hugging Face; both shipped segmentation models currently resolve weight files through `us.aws.cdn.hf.co`, covered by the `*.cdn.hf.co` source. Google Fonts stylesheet requests are allowed because the editor fetches a selected font stylesheet before inserting it into the page. The ONNX Runtime `.wasm` asset is imported by URL from the pinned runtime package and configured explicitly in both model-loading paths to replace its default jsDelivr runtime URL with the content-hashed same-origin build asset. Both policies disallow plugins and foreign frames, restrict forms and base URLs, and permit only the data/blob URLs needed for local images, workers, and exports. Root and Angel Paint HTML use `Cache-Control: no-store`; hashed JS/CSS/WASM use `public, max-age=31536000, immutable`. `check_demo.ps1` checks both exact CSP response headers in production mode; the container CI smoke also runs `nginx -t` and checks both live headers. The local Docker Engine was unavailable during this change, so those Nginx runtime checks have not yet run against a built image; they remain required before VPS exposure.

**Earlier main-checkout browser smoke, 26 November 2026:** after the primary frontend build, headless Chrome opened Vite Preview on `127.0.0.1:5192` with a fresh isolated profile. The test supplied only a synthetic in-memory `/api/auth/session` response and blocked all other `/api/*` calls. It confirmed the authenticated blank sheet, dark/rose theme toggles, five gallery entries (blank plus four drawings), selection and return to blank, and a JPEG export Blob (`image/jpeg`, `FFD8FF`, `paint-board.jpg`). A cold 390×844 reload kept the page within the viewport and both mobile panels collapsed. This historical smoke ran on Fabric 5.5.2 before the Fabric 7.4.0 migration; no real account, backend, or physical device was used. `docker compose config --quiet` and `kubectl kustomize k8s/demo` also passed. Docker Desktop could not start its engine, no Entropy port was listening, and no containers, migration, cluster, or production service were changed.
## Prepare a small VPS deployment

The app is not deployed yet. Complete the remaining deployment checks below before making it publicly reachable.

For a newly registered `.kz` domain, select hosting physically located in Kazakhstan. [KazNIC's registration FAQ](https://www.nic.kz/ru/domains/faq) says the registration application must identify server equipment in Kazakhstan; it also notes that DNS server location is not regulated. An EU VPS such as Hetzner is therefore not suitable for a new `.kz` site under the current rule.

1. Install Docker Engine/Compose and a host-level TLS reverse proxy such as Caddy. Point the domain to the server and allow inbound ports 22, 80, and 443 only. Keep PostgreSQL and application ports private.
2. In the project directory, create the private context mount points, then copy `.env.docker.example` to `.env.docker`. Set a generated database password; configure the required external services only if you intend to use them. Keep this file outside Git and restrict its permissions.

   ```bash
   mkdir -p data
   touch data/entropy_memory.md data/career_profile.md
   cp .env.docker.example .env.docker
   chmod 600 .env.docker
   ```
3. Start only the database, apply migrations, and create the first admin while the frontend remains bound to loopback:

   ```bash
   docker compose --env-file .env.docker up -d postgres
   docker compose --env-file .env.docker run --rm --no-deps backend python -m alembic upgrade head
   docker compose --env-file .env.docker run --rm --no-deps backend python -m entropy_app.users create-admin
   ```

4. Set `ENTROPY_DOCKER_AUTH_ENABLED=1` and `ENTROPY_DOCKER_AUTH_COOKIE_SECURE=1` in `.env.docker`, then start the stack:

   ```bash
   docker compose --env-file .env.docker up -d --build
   ```

5. Configure the host's Caddy site to proxy the domain to `127.0.0.1:5185`. Caddy terminates HTTPS; the included Nginx config forwards its `X-Forwarded-Proto` value to the backend so secure same-origin requests can pass the origin guard. Verify login, logout, and a drawing export through the real HTTPS domain before sharing it.

Do not expose backend port `8786` or PostgreSQL port `5432` to the public network. This deployment recipe is prepared but not verified against an actual VPS, DNS zone, host firewall, or certificate. A manual local Compose PostgreSQL dump is documented, but automated retention, off-site backups, and a rehearsed VPS restore process are not implemented. Angel Paint artwork remains browser-local and does not sync across devices.
