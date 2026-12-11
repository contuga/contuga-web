import hashlib
from collections import Counter
from datetime import timedelta

from django.conf import settings
from django.db import models
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from contuga.models import TimestampModel

UNDO_DAYS = 30
DRAFT_HOURS = 24
STATUS_CHOICES = (
    ("draft", _("Draft")),
    ("imported", _("Imported")),
    ("undone", _("Undone")),
)


class ImportProfile(TimestampModel):
    """How an account's statements are read, remembered for the next
    import."""

    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        related_name="import_profiles",
        on_delete=models.CASCADE,
    )
    account = models.OneToOneField(
        "accounts.Account", related_name="import_profile", on_delete=models.CASCADE
    )
    mapping = models.JSONField(default=dict)

    class Meta:
        verbose_name = _("Import profile")
        verbose_name_plural = _("Import profiles")


class ImportBatchQuerySet(models.QuerySet):
    def stale_drafts(self):
        cutoff = timezone.now() - timedelta(hours=DRAFT_HOURS)
        return self.filter(status=ImportBatch.DRAFT, created_at__lt=cutoff)


class ImportBatch(TimestampModel):
    """One uploaded statement. While a draft it holds the parsed rows; the
    file itself is never stored."""

    DRAFT = "draft"
    IMPORTED = "imported"
    UNDONE = "undone"
    STATUS_CHOICES = STATUS_CHOICES

    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        related_name="import_batches",
        on_delete=models.CASCADE,
    )
    account = models.ForeignKey(
        "accounts.Account",
        related_name="import_batches",
        on_delete=models.CASCADE,
        verbose_name=_("Account"),
    )
    file_name = models.CharField(_("File"), max_length=255)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=DRAFT)
    # The file's cells, kept only while the columns are chosen.
    table = models.JSONField(default=list)
    mapping = models.JSONField(default=dict)
    rows = models.JSONField(default=list)
    warnings = models.JSONField(default=list)
    counts = models.JSONField(default=dict)
    imported_at = models.DateTimeField(null=True, blank=True)
    undone_at = models.DateTimeField(null=True, blank=True)

    objects = ImportBatchQuerySet.as_manager()

    class Meta:
        ordering = ["-created_at"]
        verbose_name = _("Import")
        verbose_name_plural = _("Imports")

    def __str__(self):
        return self.file_name

    def get_absolute_url(self):
        name = "imports:preview" if self.status == self.DRAFT else "imports:detail"
        return reverse(name, kwargs={"pk": self.pk})

    @property
    def undo_until(self):
        if self.imported_at is None:
            return None
        return self.imported_at + timedelta(days=UNDO_DAYS)

    @property
    def can_undo(self):
        return self.status == self.IMPORTED and timezone.now() < self.undo_until


def fingerprints(account, rows):
    """A stable id per row, so importing an overlapping statement finds the
    rows already imported. Identical rows in one file (two coffees on the
    same day) are told apart by how many came before them."""
    seen = Counter()
    result = []
    for row in rows:
        key = "\x1f".join(
            [
                str(account.pk),
                row.date_text,
                row.type,
                str(row.amount),
                row.key,
                row.reference,
            ]
        )
        seen[key] += 1
        result.append(hashlib.sha256(f"{key}\x1f{seen[key]}".encode()).hexdigest())
    return result
