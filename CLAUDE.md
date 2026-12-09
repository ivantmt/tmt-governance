# CLAUDE.md

Instructions for AI coding agents working in this repository. Human-facing setup is in README.md.

## What this is

Internal governance app for PT Trustmetric, a licensed alternative credit scoring company in
Indonesia (OJK-regulated, ISO/IEC 27001:2022 certified, subject to UU PDP, Law 27/2022). It replaces
spreadsheets for the model registry and the risk register. Modules: Model Registry, Risk Register,
Controls / Statement of Applicability, Data Source Registry, audit log, dashboard.

Stack: Django 5.2 LTS, PostgreSQL 16 (SQLite for local dev), django-simple-history, openpyxl,
gunicorn + whitenoise. Docker Compose on a Synology DS923+ NAS, LAN-only behind the DSM reverse proxy.

## Decisions already made (do not reopen without the user)

- **Runs on the office NAS, not the cloud.** It holds governance metadata only: **never add applicant
  personal data** (NIK, phone numbers, scores, repayment records). Production scoring stays on Alibaba Cloud.
  Any future link to the cloud is pull-only from the NAS; nothing on the NAS accepts inbound internet traffic.
- **No runtime internet dependencies:** no CDNs, external fonts, analytics or SaaS calls. Static assets ship in the repo.
- **UI language is English.** The risk method's Indonesian terms stay as labels, e.g. "Sedang (Medium)".
- **Risk rating is pure likelihood × impact** on a 4×4 matrix: 1–2 Rendah, 3–8 Sedang, 9–12 Tinggi, 16 Ekstrim.
  The user explicitly chose not to escalate impact-4 risks. Treatment deadlines: Ekstrim 3 months,
  Tinggi 6, Sedang 12, counted from the assessment date.
- **The CTO is currently the only approver.** Default workflow: Peer review (group *Model Validator*), then
  CTO approval (group *Approver*).
- **Django admin is the main UI.** Custom pages so far: the dashboard, the audit log, and the status buttons on model versions.
- Legacy spreadsheet model IDs are internal only and are kept in `Model.legacy_id`.

## Invariants the code enforces (keep them, and keep their tests)

- **Separation of duties** (`registry/models.py`, `ModelApproval.clean`): developers cannot approve their
  own version; one person cannot approve two stages of the same version; stages run in order; decisions
  are recorded only while a version is *In validation*; the approver is always the signed-in user.
- **Status changes go through `ModelVersion.transition_to()`**, never by assigning `status` directly
  (importers excepted). Guards live in `check_transition()`.
- **Approval decisions are immutable** (only superusers can edit or delete them). Sending a version back to
  development marks decisions `superseded`; it never deletes them.
- **Assessments are append-only.** Re-assessing adds a `RiskAssessment` row. Rating, score and impact
  are calculated in `save()` from the active `Methodology`'s matrix. Never hard-code ratings: the method is data
  (`risks/methodology_seed.py` seeds it) and each assessment records its methodology.
- **Audit evidence is protected:** foreign keys from approvals, assessments, treatments and acceptances use
  `on_delete=PROTECT`. Accepting a risk above *Rendah* requires the Approver role.
- **Every new model that holds governance data gets `history = HistoricalRecords()`** and is registered in
  admin with `SimpleHistoryAdmin`.
- **Uploaded files are served only to signed-in staff** through `core.views.protected_media`. Do not
  expose MEDIA_ROOT as a public static path.
- **`manage.py bootstrap` must stay idempotent:** it adds what is missing and never overwrites user edits.
  New roles, permissions and seed data go there.
- Excluding an Annex A control requires a justification (Statement of Applicability rule).

## Commands

```bash
python -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt
export DJANGO_DEBUG=1                      # dev settings + SQLite (no POSTGRES_HOST)
python manage.py migrate && python manage.py bootstrap
python manage.py createsuperuser
python manage.py runserver
python manage.py test                       # run before every commit; all tests must pass
python manage.py makemigrations --check --dry-run   # must report "No changes detected" before committing
```

Full stack, as on the NAS: copy `.env.example` to `.env`, then `docker compose up -d --build`; the app is on `127.0.0.1:8010`.
Importers read a file path or `-` for stdin:
`import_model_registry <xlsx> --cto-username <user>` and
`import_risk_register <xlsx> --assessed-on YYYY-MM-DD [--create-departments]`. Both support `--dry-run`.

## Conventions

- Apps: `core` (departments, roles, dashboard, audit log, bootstrap), `datasources`, `registry`, `risks`.
  Role names live in `core/roles.py`; check roles with `has_role()`.
- Business rules go in model `clean()` / methods, not in admin or views, so importers and tests share them.
- Write a migration for every model change and commit it. Never edit an applied migration. Production data exists.
- Add tests for every new rule in the app's `tests.py`. Tests build synthetic spreadsheets; **never
  commit real company spreadsheets, exports, `.env`, `*.sqlite3` or backups.**
- Keep dependencies minimal and pinned to compatible ranges in `requirements.txt`. The NAS has 4 GB RAM.
  Current memory limits: web 768 MB, db 512 MB.
- Commit messages: imperative subject line, then a short body explaining why.

## Open work (agreed candidates, not started)

1. Model card template and peer-review validation checklist (structured, attached to `ApprovalStage` / `ModelVersion`).
2. Data source importer, once the user provides their provider/feed list.
3. Login via Synology LDAP Server (`django-auth-ldap`), keeping local accounts as fallback.
4. Later systems discussed: consent and purpose management, model monitoring summaries pulled from
   Alibaba Cloud (aggregates only), OJK reporting, data subject request and dispute tracking.

Ask the user before changing anything under "Decisions already made", before adding a dependency,
and before any change to approval or risk rules.

