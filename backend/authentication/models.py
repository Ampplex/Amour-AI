import re
import uuid
from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower
from django.contrib.auth.models import AbstractBaseUser, PermissionsMixin, BaseUserManager

class UserManager(BaseUserManager):
    def create_user(self, email, password=None, **extra_fields):
        if not email:
            raise ValueError("The Email field must be set")
        email = self.normalize_email(email)
        
        # Ensure user id is created if not supplied
        user_id = extra_fields.pop("id", str(uuid.uuid4()))
        # Set user id as their namespace
        namespace = extra_fields.pop("namespace", user_id)
        
        user = self.model(id=user_id, namespace=namespace, email=email, **extra_fields)
        if password:
            user.set_password(password)
        else:
            user.set_unusable_password()
        user.save(using=self._db)
        return user

    def create_superuser(self, email, password=None, **extra_fields):
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        return self.create_user(email, password, **extra_fields)

class User(AbstractBaseUser, PermissionsMixin):
    """
    Custom User Model for Closi AI.
    Every user id is their unique namespace in Reeve / Neo4j memory graph.
    """
    id = models.CharField(primary_key=True, max_length=128, default=uuid.uuid4, editable=False)
    # The unique memory namespace for Reeve Neo4j partition
    namespace = models.CharField(max_length=128, unique=True, db_index=True)
    
    email = models.EmailField(unique=True, db_index=True)
    username = models.CharField(max_length=64, unique=True, null=True, blank=True, db_index=True)
    name = models.CharField(max_length=255, blank=True, default="")
    given_name = models.CharField(max_length=128, blank=True, default="")
    family_name = models.CharField(max_length=128, blank=True, default="")
    picture = models.TextField(blank=True, default="")
    
    auth_provider = models.CharField(max_length=32, default="local")  # 'google' or 'local'
    google_sub = models.CharField(max_length=128, blank=True, default="", db_index=True)
    verified_email = models.BooleanField(default=False)
    reply_length = models.CharField(max_length=16, default="default", blank=True)
    
    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(default=False)
    
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = UserManager()

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = []

    class Meta:
        constraints = [
            models.UniqueConstraint(
                Lower("username"),
                condition=Q(username__isnull=False) & ~Q(username=""),
                name="uniq_auth_user_username_lower",
            ),
        ]

    @staticmethod
    def validate_username_format(raw_username: str):
        """Normalizes and validates a user-chosen handle (3–30 chars: a-z, 0-9, _)."""
        clean = (raw_username or "").strip().lstrip("@").lower()
        if not re.fullmatch(r"[a-z0-9_]{3,30}", clean):
            return None, "Username must be 3–30 characters (letters, numbers, and underscores only)."
        return clean, None

    def clean_username(self, candidate_username: str) -> str:
        """Sanitizes username: lowercase alphanumeric and underscores only."""
        clean = re.sub(r"[^a-zA-Z0-9_]", "", candidate_username.strip().lower())
        return clean or f"user_{uuid.uuid4().hex[:6]}"

    def generate_default_username(self) -> str:
        """Generates a unique non-PII handle without deriving anything from email."""
        while True:
            candidate = f"user_{uuid.uuid4().hex[:8]}"
            if not User.objects.filter(username__iexact=candidate).exclude(id=self.id).exists():
                return candidate

    def save(self, *args, **kwargs):
        if not self.id:
            self.id = str(uuid.uuid4())
        if not self.namespace:
            self.namespace = self.id
        # Normalize explicit usernames to lowercase so handles stay consistent with the DB constraint
        if self.username:
            self.username = self.username.strip().lstrip("@").lower()
        # Generate a non-PII unique handle when username is missing (never derive from email)
        if not self.username:
            self.username = self.generate_default_username()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.email} ({self.namespace})"


class EmailVerificationToken(models.Model):
    TOKEN_TYPES = (
        ("signup", "Signup Verification"),
        ("password_reset", "Password Reset"),
    )
    id = models.CharField(primary_key=True, max_length=128, default=uuid.uuid4, editable=False)
    email = models.EmailField(db_index=True)
    token = models.CharField(max_length=128, unique=True, db_index=True)
    code = models.CharField(max_length=8, blank=True, default="", db_index=True)
    token_type = models.CharField(max_length=32, choices=TOKEN_TYPES, default="signup")
    payload = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    is_used = models.BooleanField(default=False)

    class Meta:
        indexes = [
            models.Index(fields=["email", "token_type", "is_used"]),
        ]

    def is_valid(self):
        from django.utils import timezone
        return not self.is_used and timezone.now() < self.expires_at

    def __str__(self):
        return f"{self.token_type} token for {self.email} (used={self.is_used})"

