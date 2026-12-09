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
2. **File Station** → create `docker/tmt-governance/app` and `docker/tmt-governance/data` on volume 1.
3. Copy this project folder's contents into `/volume1/docker/tmt-governance/app`.
4. In that folder, copy `.env.example` to `.env` and fill it in:
   * `DJANGO_SECRET_KEY`: a long random string (the command is in the file)
   * `POSTGRES_PASSWORD`: a strong password
   * `DJANGO_ALLOWED_HOSTS` / `DJANGO_CSRF_TRUSTED_ORIGINS`: the hostname staff will use, e.g. `governance.trustmetric.local`

### 2. Start the containers

**Container Manager → Project → Create**: name `tmt-governance`, path
`/volume1/docker/tmt-governance/app`, source *Use existing docker-compose.yml* → **Build**.

Or over SSH:

```bash
cd /volume1/docker/tmt-governance/app && sudo docker compose up -d --build
```

The first build needs outbound internet access, to Docker Hub and PyPI. Running the app needs none.
On start, the app applies database migrations and seeds roles, the risk method, process areas,
Annex A controls and approval stages.

### 3. Publish it over HTTPS on the LAN

The app listens on `127.0.0.1:8010` only. DSM's reverse proxy puts HTTPS in front of it:

1. **Control Panel → Login Portal → Advanced → Reverse Proxy → Create**
   * Source: HTTPS, hostname `governance.trustmetric.local`, port 443
   * Destination: HTTP, `localhost`, port `8010`
   * **Custom Header** tab → Create → `X-Forwarded-Proto` = `https`
2. **Control Panel → Security → Certificate**: assign a certificate to that reverse proxy entry
   (your internal CA, or a self-signed one).
3. Point `governance.trustmetric.local` at the NAS IP in your office DNS, or in each PC's hosts file.
4. **Control Panel → Security → Firewall**: allow 443 from the office subnet only.

### 4. First sign-in

```bash
sudo docker exec -it tmt-governance-web python manage.py createsuperuser
```

Open `https://governance.trustmetric.local`, sign in, then add your user to the **Approver** group.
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

### 6. Backups

These are regulatory records. Keep at least one copy **off the NAS**.

1. **Control Panel → Task Scheduler → Create → Scheduled Task → User-defined script**:
   user `root`, daily, outside office hours, run command:
   ```bash
   sh /volume1/docker/tmt-governance/app/scripts/backup.sh
   ```
   It writes a database dump and a documents archive to `/volume1/backups/tmt-governance`
   and keeps 30 days.
2. **Hyper Backup**: back up `/volume1/backups/tmt-governance` to a second location
   (another NAS, USB rotated off-site, or encrypted cloud storage).
3. Optional: **Snapshot Replication** on the `docker` shared folder for quick rollbacks.
4. Rehearse a restore at least once a quarter:
   ```bash
   sh /volume1/docker/tmt-governance/app/scripts/restore.sh /volume1/backups/tmt-governance/db-YYYYMMDD-HHMMSS.dump
   ```

### Upgrading

Replace the code in `app/` (keep `.env`), then rebuild. Migrations run automatically.

```bash
cd /volume1/docker/tmt-governance/app && sudo docker compose up -d --build
```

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
