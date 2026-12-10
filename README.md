# Trustmetric Governance Hub

Internal web app that replaces the model registry and risk register spreadsheets.
It runs on the office Synology DS923+, holds **metadata only (no applicant personal data)**,
and is reachable from the office LAN only.

| Module | What it holds |
|---|---|
| **Model Registry** | Models, versions, dataset snapshots, performance metrics, documents (model cards, validation reports), client deployments, approvals |
| **Risk Register** | Risks, dated assessments, Annex A control links, treatment actions, acceptance decisions |
| **Controls (SoA)** | The 93 ISO/IEC 27001:2022 Annex A controls with applicability, justification and implementation status. Exports as a Statement of Applicability |
| **Data Source Registry** | Data providers (contracts) and data sources (classification, UU PDP legal basis, consent scope, SLA, cost) |
| **Audit log** | Every create/change/delete with who, when and before → after values (django-simple-history) |

## How the rules work

**Model approval workflow**

```
Draft → In development → In validation → Approved → Production ⇄ Suspended → Retired
                              └→ Rejected → In development
```

* Default stages: **Peer review** (group *Model Validator*), then **CTO approval** (group *Approver*).
  Stages, their order, the group they need and the risk tiers they apply to are editable under
  *Model Registry → Approval stages*.
* Blocked by the app: approving your own model; one person approving two stages of the same version;
  approving out of order; recording decisions outside *In validation*; moving to *Approved*
  without every required stage; moving to *Production* without a production date, model file hash
  and next review date; retiring without a date and reason.
* Decisions are recorded in the approver's own name and cannot be edited afterwards (superusers only).
* Sending a version back to development marks earlier decisions as superseded, so validation restarts.

**Risk method** (preloaded from `Risk_Register_TEMPLATE.xlsx`, editable under *Risk Register → Methodologies*)

* Rating = likelihood × impact: 1–2 Rendah, 3–8 Sedang, 9–12 Tinggi, 16 Ekstrim. Stored as a
  16-cell matrix, so a method change is a settings change, and each assessment records which method version it used.
* Impact is scored per dimension (reputation, operational, financial, legal) by choosing the matching
  criteria text. The overall impact is the highest of the four.
* Treatment deadlines come from the rating: Ekstrim 3 months, Tinggi 6, Sedang 12, counted from the
  assessment date. A treatment action without a due date gets that deadline.
* Re-assessing adds a new row. History is never overwritten.
* Accepting a risk rated above *Rendah* (outside the acceptance criteria) needs an *Approver*.
* Risks, versions and decisions with audit evidence cannot be deleted while that evidence exists.

## Roles

Created by `manage.py bootstrap`. Give each person one or more groups, and tick **Staff status**
so they can sign in.

| Group | Can |
|---|---|
| Viewer | View everything |
| Data Scientist | Add/edit models, versions, snapshots, metrics, documents, data sources; submit for validation |
| Model Validator | Record peer-review decisions; add metrics and documents |
| Risk & Compliance | Add/edit risks, assessments, treatments, controls, assets, data sources, departments |
| Approver | All of the above plus approve, put in production, suspend and retire versions; accept risks above criteria; edit methods and stages |

Nobody except superusers can delete records. Keep superuser accounts to one or two people.

---

## Deploying on the Synology DS923+

Tested with Docker Compose, PostgreSQL 16 and Python 3.12. The stack uses about 200 MB of RAM
(limits: 512 MB database, 768 MB app), well within the DS923+'s standard 4 GB.

### 1. Prepare the NAS

1. **Package Center** → install **Container Manager**.
2. Create the folders over SSH. Synology's Docker does **not** create missing bind-mount folders,
   and each one needs the owner its container runs as:
   ```bash
   sudo mkdir -p /volume1/docker/tmt-governance/app \
                 /volume1/docker/tmt-governance/data/media \
                 /volume1/docker/tmt-governance/data/postgres
   sudo chown 1000:1000 /volume1/docker/tmt-governance/data/media   # app user in the web image
   sudo chown 70:70 /volume1/docker/tmt-governance/data/postgres     # postgres user in postgres:16-alpine
   sudo chmod 700 /volume1/docker/tmt-governance/data/postgres
   sudo chown "$(id -un)":users /volume1/docker/tmt-governance/app
   ```
3. Copy the committed code from your workstation (only tracked files: no `.venv`, databases or spreadsheets):
   ```bash
   git archive --format=tar HEAD | ssh <user>@<nas-ip> "tar -x -C /volume1/docker/tmt-governance/app"
   ```
4. On the NAS, create `.env` with generated secrets (they are never printed):
   ```bash
   NAS_IP=<nas-ip>
   cd /volume1/docker/tmt-governance/app
   cp .env.example .env && chmod 600 .env
   sed -i \
     -e "s|^DJANGO_SECRET_KEY=.*|DJANGO_SECRET_KEY=$(openssl rand -base64 48 | tr -d '\n/+=')|" \
     -e "s|^POSTGRES_PASSWORD=.*|POSTGRES_PASSWORD=$(openssl rand -hex 24)|" \
     -e "s|^DJANGO_ALLOWED_HOSTS=.*|DJANGO_ALLOWED_HOSTS=$NAS_IP|" \
     -e "s|^DJANGO_CSRF_TRUSTED_ORIGINS=.*|DJANGO_CSRF_TRUSTED_ORIGINS=https://$NAS_IP:8443|" \
     .env
   ```
   * The office has no internal DNS (the router forwards to a public resolver), so staff use the
     NAS's fixed LAN IP and port 8443. If a hostname is added later, avoid `.local`: macOS and
     phones resolve it via mDNS, not DNS. Put the hostname in both variables.
   * Postgres reads `POSTGRES_PASSWORD` only when it first creates the database. Changing it in
     `.env` afterwards does not change the password.

### 2. Start the containers

```bash
cd /volume1/docker/tmt-governance/app && sudo docker compose up -d --build
sudo docker compose ps          # db (healthy) and web running
sudo docker compose logs web    # migrations, "Bootstrap complete.", gunicorn workers
```

The first build needs outbound internet access, to Docker Hub and PyPI. Running the app needs none.
On start, the app applies database migrations and seeds roles, the risk method, process areas,
Annex A controls and approval stages.

### 3. Publish it over HTTPS on the LAN

The app listens on `127.0.0.1:8010` only. DSM's reverse proxy puts HTTPS in front of it.

1. **Control Panel → Login Portal → Advanced → Reverse Proxy → Create**
   * Source: HTTPS, hostname `*`, port `8443`, HSTS **off** (HSTS with a private CA can lock browsers out)
   * Destination: HTTP, `localhost`, port `8010`
   * **Custom Header** tab → Create → `X-Forwarded-Proto` = `https`
2. **Certificate from a private CA.** On an admin workstation (not the NAS), with OpenSSL 3+
   (`/opt/homebrew/bin/openssl` on macOS; the system LibreSSL lacks the needed options):
   ```bash
   mkdir -p ~/tmt-governance-ca && chmod 700 ~/tmt-governance-ca && cd ~/tmt-governance-ca
   O=/opt/homebrew/bin/openssl
   # CA, 10 years, passphrase-protected key
   $O req -x509 -newkey rsa:4096 -keyout ca.key -out ca.crt -days 3650 -sha256 \
     -subj "/O=PT Trustmetric/CN=Trustmetric Internal CA" \
     -addext "basicConstraints=critical,CA:TRUE,pathlen:0" \
     -addext "keyUsage=critical,keyCertSign,cRLSign"
   # Server certificate for the NAS IP; 825 days is the maximum Apple devices accept
   $O req -x509 -newkey rsa:2048 -nodes -keyout server.key -out server.crt -days 825 -sha256 \
     -CA ca.crt -CAkey ca.key -subj "/O=PT Trustmetric/CN=<nas-ip>" \
     -addext "subjectAltName=IP:<nas-ip>" -addext "basicConstraints=critical,CA:FALSE" \
     -addext "keyUsage=critical,digitalSignature,keyEncipherment" -addext "extendedKeyUsage=serverAuth"
   chmod 600 ca.key server.key
   ```
   `ca.key` stays on that workstation (and an encrypted backup); never copy it to the NAS or the repo.
   Renew `server.crt` with the second command before it expires.
3. **Control Panel → Security → Certificate → Add → Import certificate**: private key `server.key`,
   certificate `server.crt`, intermediate `ca.crt`. Then **Settings** → assign it to the reverse proxy entry.
4. **Trust the CA on every staff device** (`ca.crt` is public; send its SHA-256 fingerprint with it):
   * Windows (admin): `certutil -addstore -f Root ca.crt`
   * macOS: `sudo security add-trusted-cert -d -r trustRoot -k /Library/Keychains/System.keychain ca.crt`
   * Firefox: `about:config` → `security.enterprise_roots.enabled` = `true`
5. **Control Panel → Security → Firewall** → enable, profile `default` → Edit Rules:
   * Allow all from `172.16.0.0/255.240.0.0` (office LAN and the Docker networks)
   * Allow all from `100.64.0.0/255.192.0.0` (Tailscale, admin only)
   * For each interface (LAN 1, LAN 2): **If no rules are matched → Deny access**

   Apply it from the office LAN. The rules also cover ports published by other containers.

Check from a staff PC: `https://<nas-ip>:8443` shows a padlock and the login page.

### 4. First sign-in

```bash
sudo docker exec -it tmt-governance-web python manage.py createsuperuser
```

Open `https://<nas-ip>:8443`, sign in, then add your user to the **Approver** group.
Create the other staff accounts under *All registers → Users*.

### 5. Import the spreadsheets

The importers read from standard input, so files don't need copying into the container. Run a
`--dry-run` first to see what will happen.

```bash
cd /volume1/docker/tmt-governance/app
```

```bash
sudo docker exec -i tmt-governance-web python manage.py import_model_registry - --cto-username <your-username> < tmt-model-registry.xlsx
```

```bash
sudo docker exec -i tmt-governance-web python manage.py import_risk_register - --assessed-on 2026-01-15 --create-departments < Risk_Register.xlsx
```

* `--assessed-on`: the template has no assessment date column. Give the date the assessment was done, since treatment deadlines are counted from it.
* Imported models get codes like `LEGACY-123`; rename them to meaningful codes such as `TMT-TELCO-SCORE`.
  The old ID stays in *Legacy ID*.
* Imported CTO approvals are flagged *imported*. Missing information (e.g. the peer review) appears
  under **Missing information** on each version and on the dashboard.
* Spreadsheet values the app couldn't map (e.g. "Area / Proses" text that isn't one of the listed
  categories) are kept in each record's **Legacy** section.

### 6. Backups and monitoring

1. **Control Panel → Shared Folder → Create** `backups`: hidden from network places, no recycle bin,
   administrators Read/Write, everyone else No access. (Hyper Backup and Snapshot Replication only
   work on shared folders; if the script creates `/volume1/backups` as a plain folder, replace it.)
2. **Control Panel → Task Scheduler → Create → Scheduled Task → User-defined script**:
   user `root`, daily at 01:30. Task Settings: *Send run details by email*, *only when the script
   terminates abnormally*. Command (scheduled tasks have a minimal PATH, and `docker` is in `/usr/local/bin`):
   ```bash
   PATH=/usr/local/bin:$PATH sh /volume1/docker/tmt-governance/app/scripts/backup.sh
   ```
   It writes a database dump and a documents archive to `/volume1/backups/tmt-governance`
   and keeps 30 days. Check a dump is readable:
   ```bash
   sudo sh -c 'f=$(ls -1t /volume1/backups/tmt-governance/db-*.dump | head -1); docker exec -i tmt-governance-db pg_restore --list < "$f" | grep -c "TABLE DATA"'
   ```
3. **Snapshot Replication** on the `backups` and `docker` shared folders: daily at 02:30,
   keep 30 daily and 12 monthly, **immutable** for 7 days (protects against deletion and ransomware).
4. **Off-NAS copy.** The current deployment keeps every copy on this NAS (RAID 1). This is an
   accepted risk; record and review it in the Risk Register. A copy elsewhere (Hyper Backup to USB rotated
   off-site, another NAS, or client-side-encrypted cloud storage) would remove it.
5. **Drive health** (Storage Manager): S.M.A.R.T. quick test weekly, extended test monthly,
   data scrubbing every 3 months, all at night.
6. **Email alerts**: **Control Panel → Notification → Email** → provider **Outlook** (Microsoft 365,
   OAuth sign-in) → *Send a test email*. Under **Rules**, enable every Critical and Warning event for
   Storage, Snapshot Replication and System. Alerts stop if the signed-in M365 account is disabled.
7. Rehearse a restore at least once a quarter:
   ```bash
   sudo sh /volume1/docker/tmt-governance/app/scripts/restore.sh /volume1/backups/tmt-governance/db-YYYYMMDD-HHMMSS.dump
   ```

### Upgrading

Copy the new code over the old (`.env` is not in git, so it is kept), then rebuild. Migrations run automatically.

```bash
git archive --format=tar HEAD | ssh <user>@<nas-ip> "tar -x -C /volume1/docker/tmt-governance/app"
```

```bash
cd /volume1/docker/tmt-governance/app && sudo docker compose up -d --build
```

`tar -x` does not remove files deleted from the repo; remove them by hand if a release deletes any.

---

## Development

```bash
python3 -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt
```

```bash
export DJANGO_DEBUG=1 && python manage.py migrate && python manage.py bootstrap && python manage.py runserver
```

```bash
DJANGO_DEBUG=1 python manage.py test
```

Without `POSTGRES_HOST` the app uses SQLite (development only).

## Code map

| Path | Contents |
|---|---|
| `registry/models.py` | Models, versions, workflow (`check_transition`, `transition_to`), approval rules (`ModelApproval.clean`) |
| `risks/models.py` | Method settings, risks, assessments (rating calculation), treatments, acceptance |
| `risks/methodology_seed.py` | The Excel template's scales, criteria and matrix |
| `risks/annex_a_2022.py` | The 93 Annex A controls |
| `datasources/models.py` | Providers and data sources |
| `core/management/commands/bootstrap.py` | Roles, permissions and seed data |
| `*/management/commands/import_*.py` | Spreadsheet importers |
| `core/views.py` | Dashboard, audit log, signed-in-only file downloads |
