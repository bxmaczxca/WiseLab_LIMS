from datetime import timedelta
import logging
import time

from django.core.management.base import BaseCommand
from django.db import close_old_connections, transaction
from django.utils import timezone

from lab.files import store_report
from lab.knowledge import index_version, ready
from lab.models import Job, KnowledgeVersion

logger = logging.getLogger(__name__)


def process_report():
    with transaction.atomic():
        pending = (
            Job.objects.select_for_update(skip_locked=True)
            .filter(
                status="pending",
                schedule__lte=timezone.now(),
            )
            .order_by("id")
            .first()
        )
        if not pending:
            return
        pending.attempts += 1
        try:
            with transaction.atomic():
                store_report(pending.record, pending.version)
        except Exception:
            logger.warning("Report generation failed for job %s.", pending.id)
            pending.status = "failed" if pending.attempts >= 3 else "pending"
            pending.schedule = timezone.now() + timedelta(seconds=30 * pending.attempts)
        else:
            pending.status = "done"
        pending.save(update_fields=["attempts", "status", "schedule"])


class Command(BaseCommand):
    help = "Process pending PDF and knowledge index jobs."

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true")

    def handle(self, *args, **options):
        counter = 0
        while True:
            if not options["once"]:
                close_old_connections()
            process_report()
            if ready() and counter % 15 == 0:
                versions = KnowledgeVersion.objects.filter(
                    state="published", indexed=False
                ).order_by("id")[:10]
                for version in versions:
                    try:
                        index_version(version)
                    except Exception:
                        logger.warning(
                            "Knowledge indexing failed for version %s.", version.pk
                        )
            if options["once"]:
                break
            time.sleep(2)
            counter += 1
