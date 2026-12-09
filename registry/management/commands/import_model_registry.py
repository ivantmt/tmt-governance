"""Import the legacy model registry spreadsheet.

Columns are matched by header name. Each row becomes a Model (if new), a
ModelVersion and, where a CTO approval date exists, an imported approval.
Imported records skip workflow checks and are flagged so the gaps are visible.
"""
import datetime
import re

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from openpyxl import load_workbook

from core.importing import open_source

from registry.models import ApprovalStage, DatasetSnapshot, Model, ModelApproval, ModelVersion

HEADERS = {
    "model id": "legacy_id",
    "description": "description",
    "version": "version",
    "development start date": "dev_start",
    "development owner": "owner",
    "training dataset": "dataset",
    "algorithm type": "algorithm",
    "cto approval": "cto_approval",
    "deployment status": "status",
    "production deployment date": "prod_date",
    "retirement date": "retire_date",
    "notes": "notes",
}

ALGORITHMS = {
    "xgboost": ModelVersion.Algorithm.XGBOOST, "xgb": ModelVersion.Algorithm.XGBOOST,
    "lightgbm": ModelVersion.Algorithm.LIGHTGBM, "lgbm": ModelVersion.Algorithm.LIGHTGBM,
    "catboost": ModelVersion.Algorithm.CATBOOST,
    "logistic regression": ModelVersion.Algorithm.LOGISTIC_REGRESSION,
    "logistic": ModelVersion.Algorithm.LOGISTIC_REGRESSION,
    "scorecard": ModelVersion.Algorithm.LOGISTIC_REGRESSION,
    "random forest": ModelVersion.Algorithm.RANDOM_FOREST,
    "neural network": ModelVersion.Algorithm.NEURAL_NETWORK,
    "rules": ModelVersion.Algorithm.RULES, "rule-based": ModelVersion.Algorithm.RULES,
}

STATUSES = {
    "production": ModelVersion.Status.PRODUCTION, "prod": ModelVersion.Status.PRODUCTION,
    "live": ModelVersion.Status.PRODUCTION,
    "development": ModelVersion.Status.IN_DEVELOPMENT, "dev": ModelVersion.Status.IN_DEVELOPMENT,
    "validation": ModelVersion.Status.IN_VALIDATION,
    "approved": ModelVersion.Status.APPROVED,
    "retired": ModelVersion.Status.RETIRED, "decommissioned": ModelVersion.Status.RETIRED,
    "suspended": ModelVersion.Status.SUSPENDED,
    "draft": ModelVersion.Status.DRAFT,
}


def as_date(value):
    if value in (None, ""):
        return None
    if isinstance(value, datetime.datetime):
        return value.date()
    if isinstance(value, datetime.date):
        return value
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%m/%d/%Y"):
        try:
            return datetime.datetime.strptime(str(value).strip(), fmt).date()
        except ValueError:
            pass
    raise CommandError(f"Cannot read date: {value!r}")


def text(value):
    return "" if value is None else str(value).strip()


class Command(BaseCommand):
    help = "Import the legacy model registry spreadsheet (.xlsx)."

    def add_arguments(self, parser):
        parser.add_argument("path", help="Path to the .xlsx file, or - to read it from standard input.")
        parser.add_argument("--sheet", help="Sheet name; defaults to the first sheet.")
        parser.add_argument("--cto-username", help="User recorded as approver for CTO approval dates.")
        parser.add_argument("--dry-run", action="store_true", help="Show what would be imported, then roll back.")

    def handle(self, path, sheet=None, cto_username=None, dry_run=False, **options):
        wb = load_workbook(open_source(path), data_only=True, read_only=True)
        ws = wb[sheet] if sheet else wb.worksheets[0]
        rows = ws.iter_rows(values_only=True)
        header = [text(h).lower() for h in next(rows)]
        columns = {HEADERS[h]: i for i, h in enumerate(header) if h in HEADERS}
        missing = {"legacy_id", "version"} - columns.keys()
        if missing:
            raise CommandError(f"Missing required columns: {', '.join(sorted(missing))}")

        cto = None
        if cto_username:
            cto = get_user_model().objects.filter(username=cto_username).first()
            if cto is None:
                raise CommandError(f"No user named {cto_username!r}. Create it first.")
        cto_stage = ApprovalStage.objects.filter(name="CTO approval").first()

        with transaction.atomic():
            created = 0
            for n, row in enumerate(rows, start=2):
                if all(v in (None, "") for v in row):
                    continue
                get = lambda key: row[columns[key]] if key in columns else None  # noqa: E731
                created += self.import_row(n, get, cto, cto_stage)
            self.stdout.write(self.style.SUCCESS(f"Imported {created} model version(s)."))
            if dry_run:
                transaction.set_rollback(True)
                self.stdout.write("Dry run: nothing saved.")

    def import_row(self, n, get, cto, cto_stage):
        legacy_id = text(get("legacy_id"))
        description = text(get("description"))
        version_label = text(get("version")) or "v1"
        model = Model.objects.filter(legacy_id=legacy_id).first()
        if model is None:
            model = Model.objects.create(
                code=f"LEGACY-{re.sub(r'[^A-Za-z0-9]+', '-', legacy_id).strip('-')}",
                name=(description[:1].upper() + description[1:])[:200] if description else f"Model {legacy_id}",
                purpose=description or "To be completed.",
                legacy_id=legacy_id,
            )
            self.stdout.write(f"  row {n}: model {model.code} created (rename it to a meaningful code)")
        if model.versions.filter(version=version_label).exists():
            self.stdout.write(self.style.WARNING(f"  row {n}: {model.code} {version_label} already exists, skipped"))
            return 0

        legacy = []
        raw_algorithm = text(get("algorithm"))
        algorithm = ALGORITHMS.get(raw_algorithm.lower(), "")
        if raw_algorithm and not algorithm:
            algorithm = ModelVersion.Algorithm.OTHER
            legacy.append(f"Algorithm: {raw_algorithm}")
        raw_status = text(get("status"))
        status = STATUSES.get(raw_status.lower())
        if status is None:
            status = ModelVersion.Status.DRAFT
            if raw_status:
                legacy.append(f"Deployment status: {raw_status}")
        owner = text(get("owner"))
        if owner:
            legacy.append(f"Development owner: {owner}")
        notes = text(get("notes"))
        if notes:
            legacy.append(f"Notes: {notes}")

        snapshot = None
        dataset = text(get("dataset"))
        if dataset:
            snapshot = DatasetSnapshot.objects.create(
                name=f"{model.code} {version_label} training data (legacy)",
                description=f"Legacy spreadsheet value: '{dataset}'. Details to be completed.",
            )

        retire = as_date(get("retire_date"))
        if retire and status == ModelVersion.Status.PRODUCTION:
            status = ModelVersion.Status.RETIRED

        version = ModelVersion.objects.create(
            model=model,
            version=version_label,
            status=status,
            development_start_date=as_date(get("dev_start")),
            algorithm=algorithm,
            dataset_snapshot=snapshot,
            production_date=as_date(get("prod_date")),
            retirement_date=retire,
            retirement_reason="Imported from legacy spreadsheet." if retire else "",
            legacy_notes="\n".join(legacy),
        )

        approved_on = as_date(get("cto_approval"))
        if approved_on:
            if cto and cto_stage:
                ModelApproval.objects.create(
                    version=version, stage=cto_stage, approver=cto, decision=ModelApproval.Decision.APPROVED,
                    decided_on=approved_on, imported=True,
                    comments="Imported from legacy spreadsheet (CTO approval date).",
                )
            else:
                version.legacy_notes += f"\nCTO approval date: {approved_on} (pass --cto-username to record it)"
                version.save(update_fields=["legacy_notes"])
        self.stdout.write(f"  row {n}: {version} imported as {version.get_status_display()}, {len(version.gaps())} gaps")
        return 1
