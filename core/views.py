import datetime
import mimetypes
from itertools import chain
from pathlib import Path

from django.apps import apps
from django.conf import settings
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.auth.decorators import login_required
from django.http import FileResponse, Http404
from django.shortcuts import render
from django.utils import timezone

from datasources.models import DataProvider
from registry.models import ModelVersion, PerformanceMetric
from risks.models import Methodology, Risk, TreatmentAction


@staff_member_required
def dashboard(request):
    today = timezone.localdate()
    warn = today + datetime.timedelta(days=settings.GOVERNANCE_WARNING_DAYS)
    method = Methodology.active()

    # Heat map of open risks by their latest current assessment.
    open_risks = Risk.objects.exclude(status=Risk.Status.CLOSED).prefetch_related("assessments__rating")
    counts, by_rating, top = {}, {}, []
    for risk in open_risks:
        a = risk.latest_assessment()
        if not a:
            continue
        counts[(a.likelihood, a.impact)] = counts.get((a.likelihood, a.impact), 0) + 1
        if a.rating:
            by_rating[a.rating.code] = by_rating.get(a.rating.code, 0) + 1
        top.append((a.score or 0, risk, a))
    top.sort(key=lambda t: (-t[0], t[1].code))

    heatmap, rating_rows = [], []
    if method:
        l_levels = list(method.likelihood_levels.order_by("-value"))
        i_levels = list(method.impact_levels.order_by("value"))
        cells = {(c.likelihood, c.impact): c.rating for c in method.cells.select_related("rating")}
        for l in l_levels:
            heatmap.append({
                "level": l,
                "cells": [
                    {"count": counts.get((l.value, i.value), 0), "rating": cells.get((l.value, i.value))}
                    for i in i_levels
                ],
            })
        rating_rows = [{"rating": r, "count": by_rating.get(r.code, 0)} for r in method.ratings.all()]
    else:
        i_levels = []

    versions = ModelVersion.objects.select_related("model", "developer")
    status_counts = {}
    for v in versions:
        status_counts[v.get_status_display()] = status_counts.get(v.get_status_display(), 0) + 1
    live = [v for v in versions if v.status == ModelVersion.Status.PRODUCTION]
    incomplete = [(v, len(v.gaps())) for v in live]
    incomplete = [t for t in incomplete if t[1]]
    review_due = [v for v in live if v.next_review_date and v.next_review_date <= warn]
    breaches = [m for m in PerformanceMetric.objects.select_related("version__model").filter(
        version__status=ModelVersion.Status.PRODUCTION) if m.breaches_threshold]

    overdue_actions = [
        t for t in TreatmentAction.objects.select_related("risk", "responsible", "responsible_department")
        .filter(status__in=["PLANNED", "IN_PROGRESS"]) if t.overdue
    ]
    expiring = DataProvider.objects.filter(contract_end__isnull=False, contract_end__lte=warn).order_by("contract_end")

    return render(request, "core/dashboard.html", {
        "today": today,
        "method": method,
        "heatmap": heatmap,
        "impact_levels": i_levels,
        "rating_rows": rating_rows,
        "top_risks": top[:10],
        "status_counts": sorted(status_counts.items()),
        "incomplete": incomplete,
        "review_due": review_due,
        "breaches": breaches,
        "overdue_actions": overdue_actions,
        "expiring": expiring,
        "warning_days": settings.GOVERNANCE_WARNING_DAYS,
    })


AUDITED_APPS = ("core", "datasources", "registry", "risks")


def _label(h):
    try:
        return str(h.instance)
    except Exception:  # related rows may be gone for deleted objects
        return f"#{h.id}"


@staff_member_required
def audit_log(request):
    """Recent changes across all registers, newest first."""
    limit = 300
    entries = []
    for model in apps.get_models():
        if model._meta.app_label not in AUDITED_APPS or not hasattr(model, "history"):
            continue
        try:
            history_model = model.history.model
        except AttributeError:
            continue
        for h in history_model.objects.select_related("history_user").order_by("-history_date")[:limit]:
            entries.append(h)
    entries.sort(key=lambda h: h.history_date, reverse=True)
    rows = []
    for h in entries[:limit]:
        changes = []
        if h.history_type == "~":
            prev = h.prev_record
            if prev is not None:
                delta = h.diff_against(prev)
                changes = [f"{c.field}: {c.old!s:.60} → {c.new!s:.60}" for c in delta.changes]
        rows.append({
            "when": h.history_date,
            "who": h.history_user,
            "action": {"+": "Created", "~": "Changed", "-": "Deleted"}[h.history_type],
            "kind": h.instance_type._meta.verbose_name,
            "object": _label(h),
            "changes": changes,
        })
    return render(request, "core/audit_log.html", {"rows": rows, "limit": limit})


@login_required
def protected_media(request, path):
    """Serve uploaded files to signed-in staff only."""
    if not request.user.is_staff:
        raise Http404
    root = Path(settings.MEDIA_ROOT).resolve()
    target = (root / path).resolve()
    if root not in target.parents or not target.is_file():
        raise Http404
    content_type, _ = mimetypes.guess_type(target.name)
    return FileResponse(open(target, "rb"), content_type=content_type or "application/octet-stream",
                        as_attachment=True, filename=target.name)
