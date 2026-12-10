from django.urls import NoReverseMatch, reverse


def navigation(request):
    """Name the header section the current page belongs to, so the shared nav can mark it."""
    path = request.path

    def under(name, **kwargs):
        try:
            return path.startswith(reverse(name, kwargs=kwargs or None))
        except NoReverseMatch:
            return False

    if path == reverse("dashboard"):
        section = "dashboard"
    elif under("audit_log"):
        section = "audit"
    elif under("admin:risks_control_changelist"):
        section = "controls"
    elif under("admin:app_list", app_label="registry"):
        section = "models"
    elif under("admin:app_list", app_label="risks"):
        section = "risks"
    elif under("admin:app_list", app_label="datasources"):
        section = "datasources"
    elif under("admin:index"):
        section = "registers"
    else:
        section = ""
    return {"nav_section": section}
