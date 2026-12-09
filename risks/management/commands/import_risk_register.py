"""Import the legacy risk register (Risk_Register_TEMPLATE.xlsx layout).

Columns are found by their Indonesian header text, so moved or inserted columns
are fine. Calculated columns (Nilai Risiko, Penerimaan, Prioritas) are ignored:
the app recalculates them from the method settings.
"""
import datetime
import re

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Q
from openpyxl import load_workbook

from core.importing import open_source

from core.models import Department
from risks.models import Asset, Control, ProcessArea, Risk, RiskAssessment, RiskControl, TreatmentAction

# Header text (normalized, lower case) prefix → field key
HEADER_PREFIXES = [
    ("area", "area"),
    ("aplikasi", "applications"),
    ("ancaman", "threat"),
    ("kerawanan", "vulnerability"),
    ("dampak risiko", "consequence"),
    ("divisi terdampak", "divisions"),
    ("aset terkait", "assets"),
    ("aspek risiko", "cia"),
    ("pemilik risiko", "owner"),
    ("refensi annex", "annex"),
    ("referensi annex", "annex"),
    ("kontrol yang ada", "existing_controls"),
    ("nilai kemungkinan", "likelihood"),
    ("nilai dampak", "impact"),
    ("rencana kontrol", "treatment"),
    ("penanggung jawab", "responsible"),
    ("target waktu", "target"),
    ("kebutuhan sumber daya", "resources"),
]

LEGACY_AREAS = {
    "registrasi dan verifikasi": "REG",
    "collection": "COL",
    "legal & hr": "LHR",
    "pengelolaan aplikasi": "APP",
    "pengelolaan fasilitas pemroses informasi": "IPF",
    "pengelolaan umum": "GEN",
}

CONTROL_REF = re.compile(r"(?:A\.)?\b([5-8])\.(\d{1,2})\b")


def norm(value):
    return re.sub(r"\s+", " ", str(value or "")).strip()


def split_items(value):
    return [p.strip(" -•\t") for p in re.split(r"[\n,;]+", str(value or "")) if p.strip(" -•\t")]


class Command(BaseCommand):
    help = "Import the legacy risk register spreadsheet (.xlsx)."

    def add_arguments(self, parser):
        parser.add_argument("path", help="Path to the .xlsx file, or - to read it from standard input.")
        parser.add_argument("--sheet", help="Sheet name; defaults to the first sheet.")
        parser.add_argument(
            "--assessed-on", required=True,
            help="Date of the assessment in the spreadsheet (YYYY-MM-DD). The template has no date column.",
        )
        parser.add_argument("--create-departments", action="store_true",
                            help="Create departments named in owner / responsible / affected columns.")
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, path, sheet=None, assessed_on=None, create_departments=False, dry_run=False, **opts):
        try:
            self.assessed_on = datetime.date.fromisoformat(assessed_on)
        except ValueError:
            raise CommandError("--assessed-on must be YYYY-MM-DD")
        self.create_departments = create_departments

        wb = load_workbook(open_source(path), data_only=True)
        ws = wb[sheet] if sheet else wb.worksheets[0]
        header_row, columns = self.find_header(ws)
        number_col = columns["area"] - 1

        with transaction.atomic():
            count = 0
            for row in ws.iter_rows(min_row=header_row + 1, values_only=True):
                number = row[number_col] if number_col >= 0 else None
                if not isinstance(number, (int, float)):
                    continue
                count += self.import_row(int(number), {k: row[i] for k, i in columns.items() if i < len(row)})
            self.stdout.write(self.style.SUCCESS(f"Imported {count} risk(s)."))
            if dry_run:
                transaction.set_rollback(True)
                self.stdout.write("Dry run: nothing saved.")

    def find_header(self, ws):
        for row in ws.iter_rows(min_row=1, max_row=10):
            found = {}
            for cell in row:
                text = norm(cell.value).lower()
                for prefix, key in HEADER_PREFIXES:
                    if text.startswith(prefix) and key not in found:
                        found[key] = cell.column - 1
            if {"area", "likelihood", "impact"} <= found.keys():
                return row[0].row, found
        raise CommandError("Could not find the header row (expected 'Area / Proses', 'Nilai Kemungkinan', 'Nilai Dampak').")

    # ---- helpers --------------------------------------------------------
    def department(self, name):
        name = norm(name)
        if not name:
            return None
        dept = Department.objects.filter(Q(name__iexact=name) | Q(code__iexact=name)).first()
        if dept is None and self.create_departments:
            code = re.sub(r"[^A-Z0-9]+", "-", name.upper()).strip("-")[:20]
            dept = Department.objects.create(code=code, name=name)
            self.stdout.write(f"    department created: {name}")
        return dept

    def user(self, name):
        name = norm(name)
        if not name:
            return None
        User = get_user_model()
        return User.objects.filter(username__iexact=name).first() or next(
            (u for u in User.objects.all() if u.get_full_name().lower() == name.lower()), None,
        )

    # ---- one row ----------------------------------------------------------
    def import_row(self, number, v):
        legacy = [f"Legacy risk number: {number}"]
        area_text = norm(v.get("area"))
        area_key = re.sub(r"^\d+\.\s*", "", area_text).lower()
        process_area = None
        if area_key in LEGACY_AREAS:
            process_area = ProcessArea.objects.filter(code=LEGACY_AREAS[area_key]).first()
        title = norm(v.get("threat")) if process_area and v.get("threat") else area_text
        if not title:
            title = f"Legacy risk {number}"
        if not process_area and area_text:
            legacy.append(f"Area / Proses (not a listed category): {area_text}")

        cia = norm(v.get("cia")).upper()
        risk = Risk(
            title=title[:300],
            process_area=process_area,
            threat=str(v.get("threat") or "").strip(),
            vulnerability=str(v.get("vulnerability") or "").strip(),
            consequence=str(v.get("consequence") or "").strip(),
            affects_confidentiality="C" in cia,
            affects_integrity="I" in cia,
            affects_availability="A" in cia,
            existing_controls_text=str(v.get("existing_controls") or "").strip(),
        )
        owner = norm(v.get("owner"))
        if owner:
            risk.owner = self.user(owner)
            if risk.owner is None:
                risk.owner_department = self.department(owner)
            if risk.owner is None and risk.owner_department is None:
                legacy.append(f"Risk owner: {owner}")
        risk.legacy_notes = "\n".join(legacy)
        risk.save()

        for name in split_items(v.get("divisions")):
            dept = self.department(name)
            if dept:
                risk.affected_departments.add(dept)
            else:
                risk.legacy_notes += f"\nAffected division: {name}"
        for field, asset_type in (("applications", Asset.AssetType.APPLICATION), ("assets", Asset.AssetType.OTHER)):
            for name in split_items(v.get(field)):
                asset, _ = Asset.objects.get_or_create(name=name[:200], defaults={"asset_type": asset_type})
                risk.assets.add(asset)
        for major, minor in CONTROL_REF.findall(str(v.get("annex") or "")):
            control = Control.objects.filter(code=f"{major}.{minor}").first()
            if control:
                RiskControl.objects.get_or_create(risk=risk, control=control)
            else:
                risk.legacy_notes += f"\nAnnex reference not found in 2022 list: {major}.{minor}"

        likelihood, impact = v.get("likelihood"), v.get("impact")
        assessment = None
        if isinstance(likelihood, (int, float)) and isinstance(impact, (int, float)):
            assessment = RiskAssessment.objects.create(
                risk=risk, assessed_on=self.assessed_on, likelihood=int(likelihood), impact=int(impact),
                rationale="Imported from legacy spreadsheet: overall impact only, no per-dimension scores.",
            )
        else:
            risk.legacy_notes += "\nNo likelihood/impact in spreadsheet: assessment needed."

        treatment = str(v.get("treatment") or "").strip()
        resources = str(v.get("resources") or "").strip()
        if treatment:
            responsible = norm(v.get("responsible"))
            action = TreatmentAction(
                risk=risk, description=treatment, resources_needed=resources,
                legacy_target=norm(v.get("target"))[:200],
            )
            action.responsible = self.user(responsible)
            if action.responsible is None:
                action.responsible_department = self.department(responsible)
            if responsible and action.responsible is None and action.responsible_department is None:
                action.description += f"\n\n(Responsible in spreadsheet: {responsible})"
            action.save()
            risk.status = Risk.Status.IN_TREATMENT
        elif resources:
            risk.legacy_notes += f"\nResources needed (no treatment plan given): {resources}"
        risk.save()

        rating = assessment.rating.label if assessment and assessment.rating else "not assessed"
        self.stdout.write(f"  {risk.code} ← row {number}: {risk.title[:60]} [{rating}]")
        return 1
