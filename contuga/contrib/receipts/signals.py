from django.db import transaction
from django.db.models.signals import post_delete, post_init, post_save, pre_save
from django.dispatch import receiver

from contuga.contrib.transactions.models import Transaction


def _delete_file_on_commit(storage, name):
    if name:
        transaction.on_commit(lambda: storage.delete(name))


# The committed receipt name is remembered on the instance when it is loaded so
# that replacing or clearing it needs no extra query on save.
@receiver(post_init, sender=Transaction, dispatch_uid="receipts_track_receipt")
def remember_receipt_name(sender, instance, **kwargs):
    # A deferred field is not in __dict__; accessing it would query the database.
    field = instance.__dict__.get("receipt")
    instance._saved_receipt_name = getattr(field, "name", field) or ""


@receiver(pre_save, sender=Transaction, dispatch_uid="receipts_replace_receipt")
def delete_replaced_receipt(sender, instance, raw=False, **kwargs):
    if raw or instance._state.adding:
        return

    old_name = instance._saved_receipt_name
    if old_name and old_name != instance.receipt.name:
        _delete_file_on_commit(instance.receipt.storage, old_name)


@receiver(post_save, sender=Transaction, dispatch_uid="receipts_saved_receipt")
def update_saved_receipt_name(sender, instance, **kwargs):
    instance._saved_receipt_name = instance.receipt.name or ""


@receiver(post_delete, sender=Transaction, dispatch_uid="receipts_delete_receipt")
def delete_receipt_with_transaction(sender, instance, **kwargs):
    _delete_file_on_commit(instance.receipt.storage, instance.receipt.name)
