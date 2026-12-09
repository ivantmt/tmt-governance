"""Role names. Each role is a Django group created by `manage.py bootstrap`."""
from django.contrib.auth.models import AbstractBaseUser

DATA_SCIENTIST = "Data Scientist"
VALIDATOR = "Model Validator"
RISK_COMPLIANCE = "Risk & Compliance"
APPROVER = "Approver"
VIEWER = "Viewer"

ALL_ROLES = [DATA_SCIENTIST, VALIDATOR, RISK_COMPLIANCE, APPROVER, VIEWER]


def has_role(user: AbstractBaseUser, role: str) -> bool:
    if user is None or not user.is_authenticated:
        return False
    return user.groups.filter(name=role).exists()
