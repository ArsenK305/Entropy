# Server demo candidate

This is a separate, authenticated **single-owner demo/admin** deployment candidate.
It uses the existing PostgreSQL, Python backend and Nginx images. It is not a
public multi-user career service or a claim of production readiness. Career,
chat, tasks and memory are shared admin records; other accounts can use only
the isolated Angel Paint module. Drawings remain in browser storage.

`compose.server.yaml` is standalone. Do not merge it with `compose.yaml` or
expose the local demo profile by changing its loopback addresses. The server
candidate fixes authentication and Secure cookies on, disables Mini App preview
and external integrations, and fixes model mode to `demo`. Career model analysis
therefore remains unavailable. A live provider needs a separate cost/privacy
decision and validation; supplying a key to the host does not enable it here.

## Before touching a real server

Kars still needs to choose/authorize the server, domain, certificate issuance
and renewal method, and protected off-server backup destination/retention.
No server, domain or public endpoint was provisioned during local preparation.
Use direct DNS for this topology: the current backend deliberately rejects
private API requests with Cloudflare proxy/tunnel headers. Do not place an
additional reverse proxy in front without reviewing client-IP trust and TLS.

Use a Linux host with Docker Engine, Compose, Python 3.12+ and sufficient disk
space for both image builds and PostgreSQL. The source tree must include the
current reviewed working files: public GitHub currently lags local work, and
a clone alone does not contain this candidate. Never copy local `.env`, user
databases, caches, resumes or private launch materials into a source release.
Keep the source revision/image digests used for each deployment.

## Prepare the private configuration

Examples below are Bash commands **on the selected server**, from the source
root. They are a runbook, not evidence that those actions have happened.

```bash
test -e .env.server || cp .env.server.example .env.server
chmod 600 .env.server
```

Fill `.env.server` with a lowercase hostname, a new 64-character lowercase hex
database password, and absolute context/TLS directories outside the source tree.
Generate the password locally using `secrets.token_hex(32)`; do not paste it into
chat, scripts or logs. Keep `ENTROPY_SERVER_BIND_ADDRESS=127.0.0.1` while preparing
and testing. Shell variables take precedence over an env file in Compose; the
checker validates the effective configuration, without printing its values.

For example, prepare two initially empty private context files only if absent:

```bash
sudo install -d -m 0750 -o 10001 -g 10001 /srv/entropy/context
for name in entropy_memory.md career_profile.md; do
  if ! sudo test -e "/srv/entropy/context/$name"; then
    sudo install -m 0600 -o 10001 -g 10001 /dev/null "/srv/entropy/context/$name"
  fi
done
```

Backend UID/GID `10001:10001` needs read/write access to those individual files.
Provide `fullchain.pem` and `privkey.pem` in the separately selected TLS directory.
Nginx UID/GID `101:101` must read them; for example, use root ownership, group
`101`, mode `0750` on the directory and `0640` on the files. The TLS directory is
mounted read-only. Do not make a real private key world-readable. Mount a
dedicated directory with actual certificate files: symlinks into an unmounted
certificate store will not resolve inside the container. The operator owns
issuance, renewal, expiry monitoring and reload after renewal.

Define one exact Compose target and validate it:

```bash
dc() { docker compose --project-name entropy-server --env-file .env.server --file compose.server.yaml "$@"; }
python3 scripts/check_server.py --env-file .env.server
# Run as an operator allowed to read the private files, if needed through sudo:
python3 scripts/check_server.py --env-file .env.server --check-files
```

The checker rejects missing settings, weak/DSN-unsafe passwords, disabled auth,
live integrations, exposed private service ports, invalid hostnames and source
tree secrets. Its file check verifies presence and a matching TLS key pair; it
does not establish certificate trust, hostname coverage, expiry or renewal.
Avoid `dc config` without `--quiet`: normal Compose output includes secrets.

## Bootstrap before starting the TLS listener

```bash
dc build
dc up --detach --wait postgres backend
dc exec backend python -m entropy_app.users create-admin
dc exec -T backend python -c "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8765/health', timeout=3).read().decode())"
dc up --detach --wait frontend
dc exec -T frontend nginx -t
```

The backend applies Alembic migrations before becoming healthy. Admin creation
is interactive; passwords are not command arguments. If users already exist,
the bootstrap command refuses to create another initial admin. Use the same
project/env file on every command. Changing the database password in the env
file does not rotate an initialized PostgreSQL account password.

Only frontend TLS is published, initially on loopback port `443`; backend and
PostgreSQL have no host ports. Internal frontend `/healthz` is liveness only.
Backend `/health` additionally checks its database. API Origin checks receive
the actual TLS scheme, and login rate limits receive the edge's real client IP.
Caller-supplied forwarded IP/scheme headers are overwritten.

Verify with the real hostname and certificate, without disabling TLS checks:

```bash
curl --resolve YOUR_DOMAIN:443:127.0.0.1 https://YOUR_DOMAIN/api/auth/session
```

Use an explicit `--cacert` for an intentionally private CA. Expect enabled auth
and an anonymous session. Then verify the browser login/logout on the chosen
domain, Secure/HttpOnly/SameSite cookie, anonymous private-API denial, non-admin
career denial, main UI and Angel Paint. Local TLS integration tests do not
replace a real browser, public DNS, device or target-server check.

## Opening public access is a later operator action

After separate authorization and successful local checks, choose the intended
network interface/firewall policy and change the bind address deliberately.
`check_server.py --allow-public-bind` acknowledges that configuration check;
it does not open ports or constitute approval. Recreate the frontend with the
same Compose target after an authorized bind change. Port `80` is not published;
the chosen certificate renewal method must account for that. No CA, tunnel,
firewall or DNS changes are performed by the repository scripts.

Nginx access logs omit query strings, referrers, cookies and authorization.
Access paths/IPs remain metadata; Docker logs are bounded to three 10 MB files
per service. Restrict log access and choose retention for the real server.
The built-in threaded Python HTTP server remains behind Nginx; load capacity,
availability under attack and concurrent usage are not established.

## Backup and recovery

The existing backup tool supports this explicit Compose file/project:

```bash
python3 scripts/backup_postgres.py --env-file .env.server \
  --compose-file compose.server.yaml --project-name entropy-server \
  --backup-directory /srv/entropy-backups
python3 scripts/verify_postgres_backup.py /srv/entropy-backups/SELECTED_ARCHIVE.dump
```

See [BACKUPS.md](BACKUPS.md) for archive format, safety checks and the independent
networkless restore verifier. Database archives include account/session data;
they are private and are not encrypted automatically. Context files are separate
from PostgreSQL, while Angel Paint drawings are separate browser exports.

For a consistent application snapshot, pause frontend/backend writes, let
accepted work finish, keep PostgreSQL running, make the database dump and a
protected copy of **both** context files, then resume the same services. Keep
the snapshot's image digests/source version with it. Off-server protected copies,
retention and alerting remain operator responsibilities.

Rehearse an actual restore into a **new project, new empty PostgreSQL volume,
separate context copies and alternate loopback TLS port**. If that project or
volume already exists, stop and inspect it; never overwrite the working stack.
Start only the new PostgreSQL service, restore with `pg_restore --exit-on-error
--no-owner --no-acl`, then start backend (migrations) and frontend. Verify login,
one known synthetic career record and both context contents. Restoring into a
new database already migrated by backend will cause conflicts, so restore first.
Decide session invalidation separately for an actual incident recovery.

Stop an actual deployment with `dc down` to retain its database. Do not use
`down --volumes` on user data. The integration test removes volumes only for its
uniquely named disposable synthetic projects.

## Reproducible local rehearsal

After building `entropy/backend:ci` and `entropy/frontend:ci`:

```bash
ENTROPY_TEST_SERVER_DEPLOYMENT=1 python3 -m unittest tests.test_server_deployment -v
```

It requires Docker Compose and OpenSSL, generates a short-lived synthetic test
certificate trusted explicitly by its test client, and publishes random
**loopback-only** TLS ports. It tests admin/non-admin/anonymous access, foreign
Origin/Host, both CSPs, query-free access logging, backup, restore into a second
stack, login after restore, career data/context recovery, and logout revocation.
It cleans only its own projects. `ENTROPY_TEST_SERVER_DIRECTORY` can select a
private scratch directory outside the repository (use D: on this Windows host);
`ENTROPY_TEST_SERVER_BACKEND_IMAGE` and `ENTROPY_TEST_SERVER_FRONTEND_IMAGE` select
already built test tags. CI runs the same opt-in rehearsal after both builds.

Local verification on 2 December 2026 passed this TLS/application recovery
rehearsal. Its self-issued certificate and localhost checks are evidence for
the candidate topology, not for a public domain, real certificate or real VPS.

References: [Compose interpolation and required values](https://docs.docker.com/compose/how-tos/environment-variables/variable-interpolation/),
[Nginx HTTPS](https://nginx.org/en/docs/http/configuring_https_servers.html),
[Nginx access-log formats](https://nginx.org/en/docs/http/ngx_http_log_module.html).
