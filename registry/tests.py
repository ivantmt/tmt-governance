import datetime

from django.contrib.auth.models import Group, User
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from core import roles

from .models import ApprovalStage, Model, ModelApproval, ModelVersion


class WorkflowTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("bootstrap", stdout=open("/dev/null", "w"))
        cls.dev = User.objects.create_user("dev", is_staff=True)
        cls.dev.groups.add(Group.objects.get(name=roles.DATA_SCIENTIST))
        cls.peer = User.objects.create_user("peer", is_staff=True)
        cls.peer.groups.add(Group.objects.get(name=roles.VALIDATOR))
        cls.cto = User.objects.create_user("cto", is_staff=True)
        cls.cto.groups.add(Group.objects.get(name=roles.APPROVER), Group.objects.get(name=roles.VALIDATOR))
        cls.peer_stage = ApprovalStage.objects.get(name="Peer review")
        cls.cto_stage = ApprovalStage.objects.get(name="CTO approval")

    def setUp(self):
        self.model = Model.objects.create(code="TMT-TELCO", name="Telco score", purpose="x", risk_tier="HIGH")
        self.v = ModelVersion.objects.create(
            model=self.model, version="v1", developer=self.dev, target_definition="90+ DPD in 6 months",
        )

    def approve(self, stage, user, decision=ModelApproval.Decision.APPROVED, **kw):
        a = ModelApproval(version=self.v, stage=stage, approver=user, decision=decision, **kw)
        a.full_clean()
        a.save()
        return a

    def test_happy_path(self):
        self.v.transition_to(ModelVersion.Status.IN_VALIDATION)
        self.approve(self.peer_stage, self.peer)
        self.approve(self.cto_stage, self.cto)
        self.v.transition_to(ModelVersion.Status.APPROVED)
        self.v.production_date = datetime.date(2026, 1, 1)
        self.v.artifact_sha256 = "a" * 64
        self.v.next_review_date = datetime.date(2027, 1, 1)
        self.v.save()
        self.v.transition_to(ModelVersion.Status.PRODUCTION)
        self.assertEqual(self.v.status, ModelVersion.Status.PRODUCTION)

    def test_cannot_skip_validation(self):
        with self.assertRaises(ValidationError):
            self.v.transition_to(ModelVersion.Status.APPROVED)

    def test_submit_requires_developer_and_target(self):
        self.v.developer = None
        self.v.target_definition = ""
        problems = self.v.check_transition(ModelVersion.Status.IN_VALIDATION)
        self.assertEqual(len(problems), 2)

    def test_approval_requires_all_stages(self):
        self.v.transition_to(ModelVersion.Status.IN_VALIDATION)
        self.approve(self.peer_stage, self.peer)
        problems = self.v.check_transition(ModelVersion.Status.APPROVED)
        self.assertIn("Missing approval: CTO approval.", problems)

    def test_developer_cannot_approve_own_model(self):
        self.v.developer = self.cto
        self.v.save()
        self.v.transition_to(ModelVersion.Status.IN_VALIDATION)
        self.approve(self.peer_stage, self.peer)
        with self.assertRaisesMessage(ValidationError, "developer of a version cannot approve"):
            self.approve(self.cto_stage, self.cto)

    def test_one_person_one_stage(self):
        self.v.transition_to(ModelVersion.Status.IN_VALIDATION)
        self.approve(self.peer_stage, self.cto)  # CTO is also in the validator group
        with self.assertRaisesMessage(ValidationError, "more than one stage"):
            self.approve(self.cto_stage, self.cto)

    def test_stage_order_enforced(self):
        self.v.transition_to(ModelVersion.Status.IN_VALIDATION)
        with self.assertRaisesMessage(ValidationError, "must be approved first"):
            self.approve(self.cto_stage, self.cto)

    def test_approver_must_have_role(self):
        self.v.transition_to(ModelVersion.Status.IN_VALIDATION)
        with self.assertRaisesMessage(ValidationError, "must be in the"):
            self.approve(self.peer_stage, self.dev)

    def test_decisions_only_during_validation(self):
        with self.assertRaisesMessage(ValidationError, "In validation"):
            self.approve(self.peer_stage, self.peer)

    def test_conditional_needs_conditions(self):
        self.v.transition_to(ModelVersion.Status.IN_VALIDATION)
        with self.assertRaisesMessage(ValidationError, "conditions"):
            self.approve(self.peer_stage, self.peer, decision=ModelApproval.Decision.CONDITIONAL)

    def test_rejection_blocks_and_resubmission_starts_over(self):
        self.v.transition_to(ModelVersion.Status.IN_VALIDATION)
        self.approve(self.peer_stage, self.peer, decision=ModelApproval.Decision.REJECTED)
        self.assertTrue(self.v.check_transition(ModelVersion.Status.APPROVED))
        self.v.transition_to(ModelVersion.Status.IN_DEVELOPMENT)
        self.assertTrue(all(a.superseded for a in self.v.approvals.all()))
        self.v.transition_to(ModelVersion.Status.IN_VALIDATION)
        self.approve(self.peer_stage, self.peer)  # allowed again after supersede

    def test_production_needs_hash_date_review(self):
        self.v.status = ModelVersion.Status.APPROVED
        self.v.save()
        problems = self.v.check_transition(ModelVersion.Status.PRODUCTION)
        self.assertEqual(len(problems), 3)

    def test_low_tier_stage_configuration(self):
        self.peer_stage.applies_to_low = False
        self.peer_stage.save()
        self.model.risk_tier = "LOW"
        self.model.save()
        self.assertEqual([s.name for s in ApprovalStage.required_for("LOW")], ["CTO approval"])

    def test_history_records_status_change(self):
        self.v.transition_to(ModelVersion.Status.IN_VALIDATION, user=self.dev)
        latest = self.v.history.first()
        self.assertEqual(latest.status, ModelVersion.Status.IN_VALIDATION)
        self.assertEqual(latest.history_user, self.dev)


class AdminTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("bootstrap", stdout=open("/dev/null", "w"))
        cls.dev = User.objects.create_user("dev", password="x", is_staff=True)
        cls.dev.groups.add(Group.objects.get(name=roles.DATA_SCIENTIST))

    def setUp(self):
        model = Model.objects.create(code="TMT-X", name="X", purpose="x", risk_tier="LOW")
        self.v = ModelVersion.objects.create(
            model=model, version="v1", developer=self.dev, target_definition="t", status="IN_VALIDATION",
        )

    def test_data_scientist_cannot_approve_via_button(self):
        self.client.force_login(self.dev)
        url = reverse("admin:registry_modelversion_transition", args=[self.v.pk, "APPROVED"])
        self.assertEqual(self.client.post(url).status_code, 403)

    def test_change_page_renders_with_buttons(self):
        self.client.force_login(self.dev)
        resp = self.client.get(reverse("admin:registry_modelversion_change", args=[self.v.pk]))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Move to In development")
        self.assertNotContains(resp, "Move to Approved")

    def test_dashboard_and_audit_log_render(self):
        self.client.force_login(self.dev)
        self.assertEqual(self.client.get(reverse("dashboard")).status_code, 200)
        self.assertEqual(self.client.get(reverse("audit_log")).status_code, 200)

    def test_dashboard_requires_login(self):
        self.assertEqual(self.client.get(reverse("dashboard")).status_code, 302)
