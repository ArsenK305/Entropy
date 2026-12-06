# Working app behind login, public browser demo

## Release scope

The root workspace uses real backend persistence and existing authorization.
The live overlay enables OpenAI for Entropy, Veltrics and Psyche with bounded
output sizes. Career analysis uses the selected profile and optional tracker
snapshot. It does not send applications or fetch a vacancy from a URL. Veltrics
can propose work; the public server does not enable a host file agent.

The public `/demo/` entry requires no account. It has synthetic career cards,
actions, drafts, chat/handoff examples, Argus events and no-payment orders.
Changes survive module navigation/reload in this tab's sessionStorage, up to
2 MB. Closing the browser session or resetting the scenario returns initial
data. If storage is denied/full, the in-memory scenario still works, but cannot
survive navigation. Angel Paint uses a separate demo user scope for local boards;
resetting career/chat does not erase drawings. No public demo request falls back
to a working API. Authentication and real credentials are never mocked outside
the `/demo/` document path.

Optional RAG/n8n/Telegram integrations remain disabled until their own server
settings are supplied. Their configuration does not prove remote availability.
The Mini App catalog is a product concept; payment and delivery are not built.
Shared career/chat/task data remain admin-only. Per-user career isolation and
public registration are outside this release.

## Update an existing installation

Run these Bash commands on the VPS in `/opt/entropy`, after the reviewed revision
has been pushed. Do not recreate `.env.server`, rotate its database password or
create a second administrator. `git pull` does not replace ignored configuration
or Docker volumes. Keep the project name `entropy-server`.

1. Check `git status --short` and `git rev-parse HEAD`. Save that SHA for rollback.
   If tracked files were edited on the server, inspect before pulling.
2. Back up the database and both context files before updating. Keep a protected
   off-server copy under an agreed retention policy. A dump alone does not
   protect memory/profile files or prove application recovery.

```bash
cd /opt/entropy
umask 077
python3 scripts/backup_postgres.py --env-file .env.server \
  --compose-file compose.server.yaml --project-name entropy-server \
  --backup-directory /srv/entropy/backups
# Use a fresh timestamped name; archive contains private context.
install -d -m 0700 /srv/entropy/backups
tar -C /srv/entropy -czf "/srv/entropy/backups/context-$(date -u +%Y%m%dT%H%M%SZ).tar.gz" context
git fetch origin codex/live-and-public-demo-2026-12-05:refs/remotes/origin/codex/live-and-public-demo-2026-12-05
# After checking the announced release branch/SHA:
git switch codex/live-and-public-demo-2026-12-05
git pull --ff-only origin codex/live-and-public-demo-2026-12-05
```

The explicit fetch also works with the original `--single-branch` clone, whose
default fetch refspec only follows the old deployment branch.

3. Enter `ENTROPY_SERVER_OPENAI_API_KEY` privately in `.env.server` on the VPS
   using an editor. Never paste the key into chat, a command argument or Git.
   Keep mode 0600. Add the optional settings shown in `.env.server.example`.
   Default tested model: `gpt-6.1-terra`, reasoning `low`, output caps
   Entropy 1600 / Veltrics 1200 / Psyche 800. These are token caps, not a dollar
   spending limit. The authorized $1 applies only to this development check;
   ongoing site usage needs the owner's OpenAI project billing controls.

4. Validate, build and start with the **same two Compose files** every time:

```bash
dc() {
  docker compose --project-name entropy-server --env-file /opt/entropy/.env.server \
    -f /opt/entropy/compose.server.yaml -f /opt/entropy/compose.live.yaml "$@"
}
python3 scripts/check_server.py --env-file .env.server --live --check-files --allow-public-bind
dc build backend frontend
dc up -d --no-build --wait
dc exec -T frontend nginx -t < /dev/null
dc ps
```

The checker does not print secrets or make model calls. Do not print `dc config`
or container environment when sharing diagnostics. Prefer immutable release image
tags through `ENTROPY_SERVER_BACKEND_IMAGE` / `ENTROPY_SERVER_FRONTEND_IMAGE`.
The application migration head is unchanged by this release.

5. Check the real HTTPS domain without `-k`: anonymous session reports auth
   enabled, `/api/state` returns 401, `/demo/` opens without login. Log in and
   verify existing records, make one deliberately bounded synthetic model
   request, reload, then visit demo in the same browser: working records must
   not appear there. Verify ordinary accounts still have only Paint access.

To keep authenticated backend model-demo mode instead, omit the live overlay and
`--live` from all commands. The public browser demo works in either mode.

## Certificate renewal

The earlier interactive deployment stopped before confirming the certificate
copy/reload hook. An enabled Certbot timer alone does not update Nginx's copied
files. Install this hook on the VPS only after checking these paths/domain:

```bash
install -d -m 0755 /etc/letsencrypt/renewal-hooks/deploy
cat > /etc/letsencrypt/renewal-hooks/deploy/entropy-server.sh <<'HOOK'
#!/bin/sh
set -eu
exec /bin/sh /opt/entropy/scripts/renew_server_tls.sh \
  /opt/entropy /srv/entropy/tls arsen.selivie.com
HOOK
chmod 0700 /etc/letsencrypt/renewal-hooks/deploy/entropy-server.sh
systemctl enable --now certbot.timer
certbot renew --cert-name arsen.selivie.com --dry-run --run-deploy-hooks
```

The script ignores other certificate lineages, copies root:101 mode 0640 and
tests Nginx before reloading. Its `docker exec` commands read `/dev/null`:
`-T` removes the TTY but still attaches stdin, which can swallow the rest of a
surrounding Bash heredoc. Port 80 must remain reachable for standalone renewal;
the application exposes only 443. Verify host/provider firewall rules and the
renewal dry run on the actual VPS. Local tests cannot establish that result.

## Rollback and evidence

Record the old SHA and images before deploying. If the new release fails, switch
back to the saved reviewed branch/revision without force/resetting server files,
restore the previous image settings and run the matching old Compose profile.
This release adds no database migration, so ordinary code rollback does not
require a database restore. A restore is a separate recovery operation into a
new inspected stack. Never run `down --volumes` against the working project.

Development checks on 5 December: both Linux images, full frontend pipeline,
live-provider synthetic checks, local browser login/demo isolation and a
disposable HTTPS base/live deployment with application backup/restore. Exact
results are recorded in `docs/CONTINUATION.md` after the final run. No command in
this document is evidence that the new release was deployed to the VPS.
