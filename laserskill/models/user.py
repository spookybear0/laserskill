from django.contrib.auth.models import AbstractUser
from django.db import models

class User(AbstractUser):
    player = models.OneToOneField(
        "Player",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="user",
    )
    google_id = models.CharField(max_length=255, unique=True, null=True, blank=True)