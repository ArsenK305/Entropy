# PostgreSQL backups

## Manual local Compose backup

`scripts/backup_postgres.py` creates a PostgreSQL custom-format archive from the Compose service named `postgres`. It streams `pg_dump` to a temporary file inside the selected backup directory, checks the archive header, asks the same container's `pg_restore` to read the complete archive, then publishes the finished file under a UTC-timestamped name. Keeping the temporary archive beside the final file avoids filling the system drive and preserves same-volume atomic publication. A SHA-256 checksum and file size are printed after success.

Run it from the repository root, using the same env file and Compose project that started the database:

```powershell
Set-Location 'D:\Gam3s\Projects\Entropy'
& .\.venv\Scripts\python.exe .\scripts\backup_postgres.py `
  --env-file .env.docker `
  --backup-directory 'D:\EntropyBackups'
```

The default output is `$env:USERPROFILE\EntropyBackups`. A different destination can be passed explicitly:

```powershell
& .\.venv\Scripts\python.exe .\scripts\backup_postgres.py `
  --env-file .env.docker `
  --backup-directory 'D:\EntropyBackups'
```

If the stack was started with a Compose project name or extra Compose files, pass those same values too:

```powershell
& .\.venv\Scripts\python.exe .\scripts\backup_postgres.py `
  --env-file .env.docker `
  --project-name entropy-demo
```

The destination must be outside the repository. The script does not print the env file or database credentials, overwrite an existing backup, delete older backups, stop services, or change database data. It reads only the named Compose `postgres` service. A failed dump or archive validation leaves no published `.dump` file.

## Rehearse a restore without touching the source database

After creating an archive, you can test the full restore separately:

```powershell
& .\.venv\Scripts\python.exe .\scripts\verify_postgres_backup.py `
  'D:\EntropyBackups\entropy-postgres-YYYYMMDDTHHMMSSZ-XXXXXXXX.dump'
```

Replace the example file name with the archive you want to check. The command creates a temporary PostgreSQL 16 container with networking disabled and its database directory on `tmpfs`. It publishes no ports and mounts no host directories. It copies the archive into that container, runs `pg_restore --exit-on-error`, and removes the container in a `finally` cleanup path. It neither connects to the Compose database nor writes beside the archive. The pinned image must already be available locally; the command does not pull an image.

This proves that the archive can be restored by the pinned PostgreSQL version, but it is not a restore plan for a real server: it does not verify application startup, external files, or recovery time. The normal CI integration test exercises the same isolated verifier using synthetic rows only.

This archive contains the PostgreSQL database only. Angel Paint drawings and editor state are stored in each browser profile's IndexedDB/local storage, not PostgreSQL; download the JPEG or editable board export if it needs an independent copy. They do not sync between browsers or devices and are not covered by this database backup. Compose mounts `data/entropy_memory.md` and `data/career_profile.md` into the backend as separate private files; they are not part of `pg_dump` and this script does not copy them. If either file matters to your recovery plan, make a separate protected copy and verify it independently.

Treat backups as private data: Entropy's database may contain conversations, task details, and career records. The local archive is not encrypted or uploaded, and the script does not implement retention or off-site storage. Keep it in a protected location and do not attach it to issues or commit it to Git. The archive check confirms that `pg_restore` can read the dump; before relying on backups for recovery, practice restoring one into a separate disposable database. Do not experiment with restore commands against the database that contains your current work.

## Scope and recovery gap

This is a manual local Compose backup path, not a managed production backup service. There is no scheduler, encryption/key management, off-site copy, retention policy, alerting, or application-level restore command. Public deployment still needs a target-server backup and retention policy plus a recovery rehearsal that includes the separately stored context files.
