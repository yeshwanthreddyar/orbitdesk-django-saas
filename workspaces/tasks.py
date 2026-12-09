from celery import shared_task
from django.db.models import Count, Sum
from django.utils import timezone
from .models import Snapshot


@shared_task
def generate_snapshot(snapshot_id):
    snapshot = Snapshot.objects.filter(pk=snapshot_id, state=Snapshot.State.QUEUED).select_related("workspace").first()
    if snapshot is None:
        return
    by_status = snapshot.workspace.invoices.values("status").annotate(total=Sum("amount"), count=Count("pk"))
    data = {"customers": snapshot.workspace.customers.count(), "invoices": {row["status"]: {"count": row["count"], "total": str(row["total"])} for row in by_status}}
    Snapshot.objects.filter(pk=snapshot_id, state=Snapshot.State.QUEUED).update(state=Snapshot.State.READY, data=data, completed_at=timezone.now())


def queue_snapshot(workspace):
    from celery.exceptions import OperationalError

    snapshot = Snapshot.objects.create(workspace=workspace)
    try:
        generate_snapshot.apply_async(args=[snapshot.pk], retry=False)
    except (OperationalError, ConnectionError, OSError):
        Snapshot.objects.filter(pk=snapshot.pk).update(state=Snapshot.State.FAILED)
    snapshot.refresh_from_db()
    return snapshot
