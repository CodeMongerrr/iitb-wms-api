from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    """One role per user. Admin access is the `admin` role, not Django's is_superuser."""

    class Role(models.TextChoices):
        ADMIN = "admin", "Admin"
        AUDITOR = "auditor", "Auditor"
        TECHNICIAN = "technician", "Technician"

    role = models.CharField(max_length=20, choices=Role.choices, default=Role.TECHNICIAN)
