import datetime
import tempfile
from io import StringIO

from django.contrib.auth.models import Group, User
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from openpyxl import Workbook

from core import roles

from . import methodology_seed as seed
from .models import Control, Methodology, Risk, RiskAcceptance, RiskAssessment, TreatmentAction, add_months


class MethodTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("bootstrap", stdout=StringIO())

    def test_matrix_matches_excel_formula(self):
        """Reproduce the spreadsheet's nested IF for all 16 cells."""
        def excel(o, n):  # o = impact, n = likelihood, as in column P
            p = o * n
            if p <= 2:
                return "LOW"
            if (o == 1 and n == 3) or (o == 4 and n in (1, 2)) or 3 <= p <= 8:
                return "MEDIUM"
            return "HIGH" if p <= 12 else "EXTREME"
        method = Methodology.active()
        for l in range(1, 5):
            for i in range(1, 5):
                self.assertEqual(method.rating_for(l, i).code, excel(i, l), f"L{l} I{i}")
                self.assertEqual(seed.rating_for(l, i), excel(i, l))

    def test_bootstrap_is_idempotent(self):
        call_command("bootstrap", stdout=StringIO())
        self.assertEqual(Control.objects.count(), 93)
        self.assertEqual(Methodology.objects.count(), 1)

    def test_add_months_clamps_month_end(self):
        self.assertEqual(add_months(datetime.date(2026, 11, 30), 3), datetime.date(2027, 2, 28))


class RiskTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("bootstrap", stdout=StringIO())
        cls.analyst = User.objects.create_user("analyst", is_staff=True)
        cls.analyst.groups.add(Group.objects.get(name=roles.RISK_COMPLIANCE))
        cls.cto = User.objects.create_user("cto", is_staff=True)
        cls.cto.groups.add(Group.objects.get(name=roles.APPROVER))

    def assess(self, risk, likelihood, assessed_on=datetime.date(2026, 1, 15), **impacts):
        a = RiskAssessment(risk=risk, likelihood=likelihood, assessed_on=assessed_on, **impacts)
        a.full_clean()
        a.save()
        return a

    def test_codes_are_sequential(self):
        a, b = Risk.objects.create(title="a"), Risk.objects.create(title="b")
        self.assertEqual((a.code, b.code), ("R-0001", "R-0002"))

    def test_impact_is_highest_dimension(self):
        risk = Risk.objects.create(title="API breach")
        a = self.assess(risk, 3, impact_reputation=2, impact_legal=4)
        self.assertEqual((a.impact, a.score, a.rating.code), (4, 12, "HIGH"))
        self.assertEqual(a.treatment_due_date, datetime.date(2026, 7, 15))

    def test_impact_required(self):
        with self.assertRaises(ValidationError):
            self.assess(Risk.objects.create(title="x"), 2)

    def test_values_outside_scale_rejected(self):
        with self.assertRaises(ValidationError):
            self.assess(Risk.objects.create(title="x"), 5, impact_financial=1)

    def test_reassessment_keeps_history(self):
        risk = Risk.objects.create(title="x")
        self.assess(risk, 4, impact_operational=4)
        self.assess(risk, 2, assessed_on=datetime.date(2026, 6, 1), impact_operational=2)
        self.assertEqual(risk.assessments.count(), 2)
        self.assertEqual(risk.latest_assessment().rating.code, "MEDIUM")

    def test_treatment_due_date_defaults_from_rating(self):
        risk = Risk.objects.create(title="x")
        self.assess(risk, 4, impact_operational=4)  # Extreme: 3 months
        t = TreatmentAction.objects.create(risk=risk, description="fix")
        self.assertEqual(t.due_date, datetime.date(2026, 4, 15))
        self.assertTrue(t.overdue or t.due_date >= datetime.date.today())

    def test_acceptance_outside_criteria_needs_approver(self):
        risk = Risk.objects.create(title="x")
        a = self.assess(risk, 3, impact_legal=3)  # High
        acc = RiskAcceptance(risk=risk, assessment=a, decided_by=self.analyst, rationale="r",
                             valid_until=datetime.date(2099, 1, 1))
        with self.assertRaisesMessage(ValidationError, "Only an Approver"):
            acc.full_clean()
        acc.decided_by = self.cto
        acc.full_clean()

    def test_low_risk_acceptance_open_to_analyst(self):
        risk = Risk.objects.create(title="x")
        a = self.assess(risk, 1, impact_legal=1)
        RiskAcceptance(risk=risk, assessment=a, decided_by=self.analyst, rationale="r",
                       valid_until=datetime.date(2099, 1, 1)).full_clean()

    def test_assessed_risk_cannot_be_deleted(self):
        from django.db.models import ProtectedError
        risk = Risk.objects.create(title="x")
        self.assess(risk, 1, impact_legal=1)
        with self.assertRaises(ProtectedError):
            risk.delete()

    def test_excluding_control_needs_justification(self):
        c = Control.objects.get(code="7.4")
        c.applicable = False
        with self.assertRaises(ValidationError):
            c.full_clean()


class ImportAndExportTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("bootstrap", stdout=StringIO())

    def template_file(self):
        """A file with the same layout as Risk_Register_TEMPLATE.xlsx (synthetic content)."""
        wb = Workbook()
        ws = wb.active
        ws["A1"] = "No. Risiko"
        headers = ["Area  / Proses", "Aplikasi", "Ancaman\n(Kejadian Risiko)", "Kerawanan\n(Penyebab Risiko)",
                   "Dampak Risiko", "Divisi Terdampak", "Aset Terkait", "Aspek Risiko\nC / I / A",
                   "Pemilik Risiko\n(Risk Owner)", "Refensi Annex", "Kontrol Yang Ada Saat Ini",
                   "Nilai Kemungkinan", "Nilai \nDampak", "NILAI RISIKO", "Penerimaan Risiko", "Prioritas",
                   "Rencana Kontrol Tambahan", "Penanggung Jawab", "Target Waktu", "Kebutuhan Sumber Daya"]
        for i, h in enumerate(headers, start=3):
            ws.cell(row=2, column=i, value=h)
        ws.append([None, 1, "Pengelolaan Aplikasi", "Scoring API", "Brute force login", "Weak MFA", "Breach",
                   "IT", "API server", "C, A", "IT", "A.8.5, 5.15", "WAF", 3, 3, "=x", "=x", "=x",
                   "Enforce MFA", "IT", "Q1", "Licence"])
        ws.append([None, 2, "Something else", None, None, None, None, None, None, None, None, None, 1, 2])
        ws.append([None, None, None, None, None, None, None, None, None, None, None, None, None, "TERIMA"])
        f = tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False)
        wb.save(f.name)
        return f.name

    def test_import_risk_register(self):
        out = StringIO()
        call_command("import_risk_register", self.template_file(), "--assessed-on", "2026-01-15",
                     "--create-departments", stdout=out)
        self.assertEqual(Risk.objects.count(), 2)
        r1 = Risk.objects.get(code="R-0001")
        self.assertEqual(r1.process_area.code, "APP")
        self.assertEqual(r1.title, "Brute force login")
        self.assertEqual(r1.cia, "CA")
        self.assertEqual(sorted(c.code for c in r1.controls.all()), ["5.15", "8.5"])
        self.assertEqual(r1.latest_assessment().rating.code, "HIGH")
        self.assertEqual(r1.treatments.get().due_date, datetime.date(2026, 7, 15))
        self.assertEqual(r1.owner_department.name, "IT")
        r2 = Risk.objects.get(code="R-0002")
        self.assertIn("No likelihood/impact", r2.legacy_notes)

    def test_import_model_registry(self):
        wb = Workbook()
        ws = wb.active
        ws.append(["Model ID", "Description", "Version", "Development Start Date", "Development Owner",
                   "Training Dataset", "Algorithm Type", "CTO Approval", "Deployment Status",
                   "Production Deployment Date", "Retirement Date", "Notes"])
        ws.append([7, "telco model", "v1", datetime.datetime(2025, 5, 1), "someone", "internal", "XGBoost",
                   datetime.datetime(2025, 8, 1), "production", datetime.datetime(2025, 9, 1), None, None])
        path = tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False).name
        wb.save(path)
        User.objects.create_user("cto").groups.add(Group.objects.get(name=roles.APPROVER))
        call_command("import_model_registry", path, "--cto-username", "cto", stdout=StringIO())
        from registry.models import ModelVersion
        v = ModelVersion.objects.get()
        self.assertEqual((v.model.code, v.status, v.algorithm), ("LEGACY-7", "PRODUCTION", "XGBOOST"))
        self.assertTrue(v.approvals.get().imported)
        self.assertIn("Approval: Peer review", v.gaps())
        # Running again does not duplicate.
        call_command("import_model_registry", path, "--cto-username", "cto", stdout=StringIO())
        self.assertEqual(ModelVersion.objects.count(), 1)

    def test_exports(self):
        admin = User.objects.create_superuser("admin", "", "x")
        self.client.force_login(admin)
        Risk.objects.create(title="x")
        resp = self.client.post(reverse("admin:risks_risk_changelist"), {
            "action": "export_register", "_selected_action": list(Risk.objects.values_list("pk", flat=True)),
        })
        self.assertEqual(resp["Content-Type"].split(";")[0], "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        resp = self.client.post(reverse("admin:risks_control_changelist"), {
            "action": "export_soa", "_selected_action": list(Control.objects.values_list("pk", flat=True)),
        })
        self.assertIn("statement-of-applicability", resp["Content-Disposition"])

    def test_risk_admin_pages_render(self):
        admin = User.objects.create_superuser("admin", "", "x")
        self.client.force_login(admin)
        risk = Risk.objects.create(title="x")
        self.assertEqual(self.client.get(reverse("admin:risks_risk_change", args=[risk.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse("admin:risks_risk_add")).status_code, 200)

    def test_add_assessment_through_admin_sets_assessor(self):
        admin = User.objects.create_superuser("admin", "", "x")
        self.client.force_login(admin)
        url = reverse("admin:risks_risk_add")
        page = self.client.get(url)
        data = {}
        for formset in page.context["inline_admin_formsets"]:
            mgmt = formset.formset.management_form
            for name, field in mgmt.fields.items():
                data[f"{formset.formset.prefix}-{name}"] = mgmt.initial.get(name, field.initial or 0)
        data.update({"title": "New risk", "risk_type": "INFOSEC", "status": "OPEN"})
        prefix = [f.formset.prefix for f in page.context["inline_admin_formsets"]
                  if f.formset.model is RiskAssessment and f.opts.__class__.__name__ == "NewAssessmentInline"][0]
        data.update({
            f"{prefix}-TOTAL_FORMS": 1, f"{prefix}-0-kind": "CURRENT", f"{prefix}-0-assessed_on": "2026-01-15",
            f"{prefix}-0-likelihood": "2", f"{prefix}-0-impact_financial": "3",
        })
        resp = self.client.post(url, data)
        self.assertEqual(resp.status_code, 302, getattr(resp, "context", {}) and resp.context.get("errors"))
        a = RiskAssessment.objects.get()
        self.assertEqual((a.assessor, a.rating.code), (admin, "MEDIUM"))
