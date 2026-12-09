"""Create roles, the risk method, process areas, Annex A controls and approval stages.

Safe to run repeatedly: it only adds what is missing and never overwrites edits.
"""
from django.apps import apps
from django.contrib.auth.models import Group, Permission
from django.core.management.base import BaseCommand
from django.db import transaction

from core import roles
from registry.models import ApprovalStage
from risks import annex_a_2022, methodology_seed as seed
from risks.models import (
    Control,
    ImpactLevel,
    LikelihoodLevel,
    Methodology,
    ProcessArea,
    RatingLevel,
    RatingMatrixCell,
)

APP_LABELS = ("core", "datasources", "registry", "risks")


def perms(app_label, actions, models=None):
    """Permissions for `actions` (add/change/delete/view) on models of an app."""
    result = []
    for model in apps.get_app_config(app_label).get_models():
        name = model._meta.model_name
        if name.startswith("historical"):
            continue
        if models is not None and name not in models:
            continue
        for action in actions:
            result.append(f"{app_label}.{action}_{name}")
    return result


def view_all():
    return [p for label in APP_LABELS for p in perms(label, ["view"])]


ROLE_PERMISSIONS = {
    roles.VIEWER: lambda: view_all(),
    roles.DATA_SCIENTIST: lambda: view_all()
    + perms("registry", ["add", "change"], {"model", "modelversion", "datasetsnapshot", "performancemetric", "document"})
    + perms("datasources", ["add", "change"]),
    roles.VALIDATOR: lambda: view_all()
    + perms("registry", ["add"], {"modelapproval"})
    + perms("registry", ["add", "change"], {"performancemetric", "document"}),
    roles.RISK_COMPLIANCE: lambda: view_all()
    + perms("risks", ["add", "change"], {
        "risk", "riskassessment", "riskcontrol", "treatmentaction", "riskacceptance", "asset", "control",
    })
    + perms("datasources", ["add", "change"])
    + perms("core", ["add", "change"]),
    roles.APPROVER: lambda: view_all()
    + [p for label in APP_LABELS for p in perms(label, ["add", "change"])],
}


class Command(BaseCommand):
    help = "Seed roles, risk method, process areas, ISO 27001:2022 Annex A controls and approval stages."

    @transaction.atomic
    def handle(self, *args, **options):
        self.seed_roles()
        self.seed_methodology()
        self.seed_process_areas()
        self.seed_controls()
        self.seed_stages()
        self.stdout.write(self.style.SUCCESS("Bootstrap complete."))

    def seed_roles(self):
        for role, builder in ROLE_PERMISSIONS.items():
            group, created = Group.objects.get_or_create(name=role)
            wanted = []
            for code in builder():
                app_label, codename = code.split(".")
                wanted.append(Permission.objects.get(content_type__app_label=app_label, codename=codename))
            group.permissions.add(*wanted)
            self.stdout.write(f"  role {role}: {'created' if created else 'updated'} ({len(wanted)} permissions)")

    def seed_methodology(self):
        method, created = Methodology.objects.get_or_create(
            name=seed.NAME,
            defaults={"notes": "Imported from Risk_Register_TEMPLATE.xlsx. Rating = likelihood × impact."},
        )
        if not created:
            self.stdout.write("  risk method already present")
            return
        for value, label, criteria in seed.LIKELIHOOD:
            LikelihoodLevel.objects.create(methodology=method, value=value, label=label, criteria=criteria)
        for value, label, rep, ops, fin, legal in seed.IMPACT:
            ImpactLevel.objects.create(
                methodology=method, value=value, label=label,
                reputation=rep, operational=ops, financial=fin, legal=legal,
            )
        ratings = {}
        for code, label, rank, acceptance, priority, months, colour in seed.RATINGS:
            ratings[code] = RatingLevel.objects.create(
                methodology=method, code=code, label=label, rank=rank, acceptance=acceptance,
                priority=priority, treatment_months=months, colour=colour,
            )
        for l, *_ in seed.LIKELIHOOD:
            for i, *_ in seed.IMPACT:
                RatingMatrixCell.objects.create(
                    methodology=method, likelihood=l, impact=i, rating=ratings[seed.rating_for(l, i)],
                )
        if not Methodology.objects.filter(is_active=True).exists():
            method.is_active = True
            method.save()
        self.stdout.write("  risk method created")

    def seed_process_areas(self):
        n = 0
        for code, name in seed.PROCESS_AREAS:
            _, created = ProcessArea.objects.get_or_create(code=code, defaults={"name": name})
            n += created
        self.stdout.write(f"  process areas: {n} added")

    def seed_controls(self):
        n = 0
        for code, title in annex_a_2022.CONTROLS:
            _, created = Control.objects.get_or_create(
                code=code,
                defaults={"title": title, "theme": annex_a_2022.THEMES[code.split(".")[0]], "is_annex_a": True},
            )
            n += created
        self.stdout.write(f"  Annex A controls: {n} added")

    def seed_stages(self):
        if ApprovalStage.objects.exists():
            self.stdout.write("  approval stages already present")
            return
        ApprovalStage.objects.create(
            name="Peer review", order=10, required_role=Group.objects.get(name=roles.VALIDATOR),
            guidance=(
                "Check: target definition and sample; out-of-time performance; stability (PSI); "
                "feature leakage; reason codes make sense; data sources have a valid legal basis; "
                "limitations documented in the model card."
            ),
        )
        ApprovalStage.objects.create(
            name="CTO approval", order=20, required_role=Group.objects.get(name=roles.APPROVER),
            guidance="Review the peer review outcome, open conditions and linked risks before approving.",
        )
        self.stdout.write("  approval stages created")
