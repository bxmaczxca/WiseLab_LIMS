import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone


class Laboratory(models.Model):
    code = models.CharField(max_length=32, unique=True)
    name = models.CharField(max_length=120)
    site = models.CharField(max_length=120)


class Station(models.Model):
    lab = models.ForeignKey(Laboratory, on_delete=models.PROTECT)
    code = models.CharField(max_length=40, unique=True)
    name = models.CharField(max_length=100)


class Membership(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    lab = models.ForeignKey(Laboratory, on_delete=models.PROTECT)
    role = models.CharField(max_length=32)
    station = models.ForeignKey(Station, on_delete=models.PROTECT)
    valid_from = models.DateTimeField(default=timezone.now)
    valid_until = models.DateTimeField(null=True, blank=True)
    enabled = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["user", "lab", "role"], name="unique_lab_role"
            )
        ]


class Delegation(models.Model):
    lab = models.ForeignKey(Laboratory, on_delete=models.PROTECT)
    principal = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    delegate = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    role = models.CharField(max_length=32)
    starts = models.DateTimeField()
    ends = models.DateTimeField()
    revoked = models.BooleanField(default=False)


class ControlledRecord(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    lab = models.ForeignKey(Laboratory, on_delete=models.PROTECT)
    kind = models.CharField(max_length=24)
    code = models.CharField(max_length=80)
    title = models.CharField(max_length=180)
    state = models.CharField(max_length=24, default="draft")
    version = models.PositiveIntegerField(default=1)
    data = models.JSONField(default=dict)
    parent = models.ForeignKey(
        "self", null=True, on_delete=models.PROTECT, related_name="children"
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    assigned_to = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+"
    )
    updated_at = models.DateTimeField(auto_now=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["lab", "code"], name="unique_lab_record_code"
            )
        ]
        indexes = [models.Index(fields=["lab", "kind", "state"])]


class AppendOnlyQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise TypeError("This record is append-only.")

    def delete(self):
        raise TypeError("This record is append-only.")


class AppendOnly(models.Model):
    objects = AppendOnlyQuerySet.as_manager()

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise TypeError("This record is append-only.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise TypeError("This record is append-only.")


class Revision(AppendOnly):
    record = models.ForeignKey(
        ControlledRecord, on_delete=models.PROTECT, related_name="revisions"
    )
    version = models.PositiveIntegerField()
    content = models.JSONField()
    digest = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["record", "version"], name="unique_record_revision"
            )
        ]


class ResultEntry(AppendOnly):
    record = models.ForeignKey(
        ControlledRecord, on_delete=models.PROTECT, related_name="entries"
    )
    revision = models.ForeignKey(Revision, on_delete=models.PROTECT)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    original = models.CharField(max_length=128)
    calculated = models.CharField(max_length=128)
    unit = models.CharField(max_length=32)
    disposition = models.CharField(max_length=24)
    reason = models.CharField(max_length=500, blank=True)
    previous = models.ForeignKey("self", null=True, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)


class Hold(models.Model):
    test = models.ForeignKey(
        ControlledRecord, on_delete=models.PROTECT, related_name="holds"
    )
    code = models.CharField(max_length=32)
    reason = models.CharField(max_length=500)
    opened_at = models.DateTimeField(auto_now_add=True)
    closed_at = models.DateTimeField(null=True)
    resolution = models.CharField(max_length=500, blank=True)


class AuditEvent(AppendOnly):
    lab = models.ForeignKey(Laboratory, on_delete=models.PROTECT)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    actor_name = models.CharField(max_length=160)
    object_id = models.CharField(max_length=80)
    object_version = models.PositiveIntegerField(default=1)
    object_class = models.CharField(max_length=80)
    object_key = models.CharField(max_length=80)
    method = models.CharField(max_length=120)
    operation_type = models.CharField(max_length=40)
    station_code = models.CharField(max_length=40)
    station_name = models.CharField(max_length=100)
    occurred_at = models.DateTimeField(default=timezone.now)
    timezone_name = models.CharField(max_length=48, default="Asia/Shanghai")
    signed = models.BooleanField(default=False)
    page_en = models.CharField(max_length=80)
    page_zh = models.CharField(max_length=100)
    button_en = models.CharField(max_length=80)
    button_zh = models.CharField(max_length=100)
    before = models.JSONField(default=dict)
    after = models.JSONField(default=dict)
    reason = models.CharField(max_length=500, blank=True)
    request_id = models.UUIDField(default=uuid.uuid4)

    class Meta:
        indexes = [
            models.Index(fields=["lab", "occurred_at"]),
            models.Index(fields=["lab", "object_id"]),
        ]


class SignatureRule(AppendOnly):
    lab = models.ForeignKey(Laboratory, on_delete=models.PROTECT)
    action = models.CharField(max_length=60)
    version = models.PositiveIntegerField(default=1)
    meaning = models.CharField(max_length=160)
    roles = models.JSONField(default=list)
    remark_required = models.BooleanField(default=False)
    enabled = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["lab", "action", "version"], name="unique_signature_rule"
            )
        ]


class Signature(AppendOnly):
    revision = models.ForeignKey(
        Revision, on_delete=models.PROTECT, related_name="signatures"
    )
    signer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    signer_name = models.CharField(max_length=160)
    action = models.CharField(max_length=60)
    meaning = models.CharField(max_length=160)
    rule_version = models.PositiveIntegerField()
    position = models.PositiveIntegerField()
    remark = models.CharField(max_length=500, blank=True)
    digest = models.CharField(max_length=64)
    signed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["revision", "action", "position"],
                name="unique_signing_position",
            )
        ]


class Receipt(AppendOnly):
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    key = models.UUIDField()
    fingerprint = models.CharField(max_length=64)
    result = models.JSONField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["actor", "key"], name="unique_request_receipt"
            )
        ]


class PrivateFile(AppendOnly):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    record = models.ForeignKey(
        ControlledRecord, on_delete=models.PROTECT, related_name="files"
    )
    version = models.PositiveIntegerField()
    purpose = models.CharField(max_length=16)
    name = models.CharField(max_length=180)
    storage_key = models.CharField(max_length=200, unique=True)
    digest = models.CharField(max_length=64)


class Job(models.Model):
    record = models.ForeignKey(ControlledRecord, on_delete=models.PROTECT)
    version = models.PositiveIntegerField()
    kind = models.CharField(max_length=16)
    status = models.CharField(max_length=16, default="pending")
    attempts = models.PositiveIntegerField(default=0)
    schedule = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["record", "version", "kind"], name="unique_record_job"
            )
        ]
        indexes = [models.Index(fields=["status", "schedule"])]


class KnowledgeDocument(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    lab = models.ForeignKey(Laboratory, on_delete=models.PROTECT)
    title = models.CharField(max_length=180)
    category = models.CharField(max_length=20)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["lab", "title"], name="unique_knowledge_title"
            )
        ]


class KnowledgeVersion(models.Model):
    document = models.ForeignKey(
        KnowledgeDocument, on_delete=models.PROTECT, related_name="versions"
    )
    version = models.PositiveIntegerField()
    name = models.CharField(max_length=180)
    storage_key = models.CharField(max_length=200, unique=True)
    digest = models.CharField(max_length=64)
    state = models.CharField(max_length=16, default="draft")
    indexed = models.BooleanField(default=False)
    roles = models.JSONField(default=list)
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["document", "version"], name="unique_knowledge_version"
            )
        ]


class KnowledgeChunk(models.Model):
    version = models.ForeignKey(
        KnowledgeVersion, on_delete=models.PROTECT, related_name="chunks"
    )
    locator = models.CharField(max_length=160)
    order = models.PositiveIntegerField()
    text = models.TextField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["version", "order"], name="unique_knowledge_chunk"
            )
        ]
