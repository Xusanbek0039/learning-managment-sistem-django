"""AI Boşqariş — admin AI agenti uçun suhbat va audit modellari.

* ``AIAdminConversation`` / ``AIAdminMessage`` — admin bilan AI suhbati
  (har admin faqat öz suhbatlarini köradi).
* ``AIAdminAction`` — AI taklif qilgan yoki bajargan HAR BIR amal (öqiş ham,
  yoziş ham) uçun audit yozuvi. Yoziş amallari avval ``pending`` holatda
  saqlanadi va FAQAT admin tasdiqlagandan söng, saqlangan (server tomonda
  tekşirilgan) payload asosida bajariladi.
"""
import hashlib
import hmac
import json
import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone


def canonical_json(data) -> str:
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(',', ':'), default=str)


def payload_digest(payload) -> str:
    return hashlib.sha256(canonical_json(payload).encode('utf-8')).hexdigest()


class AIAdminConversation(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name='ai_admin_conversations', verbose_name="Admin",
    )
    title = models.CharField(max_length=200, blank=True, default='')
    is_archived = models.BooleanField(default=False, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-updated_at']
        verbose_name = "AI admin suhbati"
        verbose_name_plural = "AI admin suhbatlari"

    def __str__(self):
        return f"#{self.pk} {self.user_id} {self.title[:40]}"


class AIAdminMessage(models.Model):
    ROLE_CHOICES = (
        ('user', 'Admin'),
        ('assistant', 'AI'),
        ('tool', 'Tool natijasi'),
    )
    conversation = models.ForeignKey(
        AIAdminConversation, on_delete=models.CASCADE, related_name='messages',
    )
    role = models.CharField(max_length=12, choices=ROLE_CHOICES)
    content = models.TextField(blank=True, default='')
    # assistant: OpenAI tool_calls röyxati; tool: {"tool_call_id", "name"}
    tool_data = models.JSONField(default=dict, blank=True)
    # UI uçun: shu xabar bilan boğliq taklif (preview) id lari
    action_ids = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ['created_at', 'id']

    def __str__(self):
        return f"{self.role}: {self.content[:50]}"


class AIAdminAction(models.Model):
    STATUS_PENDING = 'pending'
    STATUS_SUCCESS = 'success'
    STATUS_FAILED = 'failed'
    STATUS_REJECTED = 'rejected'
    STATUS_EXPIRED = 'expired'
    STATUS_CHOICES = (
        (STATUS_PENDING, 'Tasdiq kutilmoqda'),
        (STATUS_SUCCESS, 'Muvaffaqiyatli'),
        (STATUS_FAILED, 'Xatolik'),
        (STATUS_REJECTED, 'Bekor qilindi'),
        (STATUS_EXPIRED, 'Muddati ötdi'),
    )
    OP_CHOICES = (
        ('read', "Öqiş"),
        ('create', "Yaratiş"),
        ('update', "Tahrirlaş"),
        ('delete', "Öçiriş"),
    )

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
        related_name='ai_admin_actions', verbose_name="Admin",
    )
    conversation = models.ForeignKey(
        AIAdminConversation, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='actions',
    )
    instruction = models.TextField(blank=True, default='', verbose_name="Admin topşirigi")
    interpretation = models.TextField(blank=True, default='', verbose_name="AI talqini")
    tool_name = models.CharField(max_length=80, db_index=True)
    operation_type = models.CharField(max_length=10, choices=OP_CHOICES, db_index=True)
    description = models.CharField(max_length=500, blank=True, default='')
    target_label = models.CharField(max_length=500, blank=True, default='')
    target = models.JSONField(default=dict, blank=True)
    payload = models.JSONField(default=dict, blank=True)
    payload_hash = models.CharField(max_length=64, blank=True, default='')
    preview = models.JSONField(default=dict, blank=True)
    requires_typed_confirmation = models.BooleanField(default=False)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=STATUS_PENDING, db_index=True)
    result = models.JSONField(default=dict, blank=True)
    error = models.TextField(blank=True, default='')
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    decided_at = models.DateTimeField(null=True, blank=True)
    executed_at = models.DateTimeField(null=True, blank=True)

    PENDING_TTL_MINUTES = 30

    class Meta:
        ordering = ['-created_at']
        verbose_name = "AI admin amali"
        verbose_name_plural = "AI admin amallari (audit)"
        indexes = [
            models.Index(fields=['user', '-created_at']),
            models.Index(fields=['status', '-created_at']),
        ]

    def __str__(self):
        return f"{self.tool_name} [{self.status}]"

    @property
    def is_expired(self):
        return (
            self.status == self.STATUS_PENDING
            and timezone.now() - self.created_at > timezone.timedelta(minutes=self.PENDING_TTL_MINUTES)
        )

    def approval_token(self) -> str:
        """Tasdiq tokeni: amal id + admin + payload xeşiga HMAC bilan boğlangan.

        Payload özgarsa (yoki boşqa admin tasdiqlamoqçi bölsa) token mos kelmaydi.
        """
        msg = f"{self.pk}:{self.user_id}:{self.payload_hash}".encode('utf-8')
        key = (settings.SECRET_KEY + ':ai_boshqaruv').encode('utf-8')
        return hmac.new(key, msg, hashlib.sha256).hexdigest()

    def verify_token(self, token: str) -> bool:
        if not token or not isinstance(token, str):
            return False
        if payload_digest(self.payload) != self.payload_hash:
            return False
        return hmac.compare_digest(self.approval_token(), token)
