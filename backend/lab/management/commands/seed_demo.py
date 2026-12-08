import os
import uuid
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from lab.actions import create, perform
from lab.models import ControlledRecord, Laboratory
from .setup_lab import Command as SetupCommand


class Command(BaseCommand):
    help = (
        "Create a small, reproducible sample dataset in the isolated demo environment."
    )

    @transaction.atomic
    def handle(self, *args, **options):
        if not settings.DEMO:
            raise CommandError("Demo data is available only in demo mode.")
        SetupCommand(stdout=self.stdout).handle(demo=True)
        lab = Laboratory.objects.select_for_update().get(code="DEMO-QC")
        if ControlledRecord.objects.filter(
            lab=lab, kind="standard", title="演示含量标准"
        ).exists():
            self.stdout.write("Demo data already initialized.")
            return

        def actor(role):
            return get_user_model().objects.get(username=f"demo-{role}")

        def add(role, kind, data):
            result = create(actor(role), lab, kind, data, uuid.uuid4())
            return ControlledRecord.objects.get(pk=result["id"])

        def step(role, record, action, **data):
            record.refresh_from_db()
            return perform(
                actor(role),
                record,
                action,
                {"version": record.version, **data},
                uuid.uuid4(),
            )

        password = os.environ["WISELAB_DEMO_PASSWORD"]
        standard = add(
            "admin",
            "standard",
            {
                "title": "演示含量标准",
                "item": "含量测定",
                "unit": "%",
                "method": "DEMO-M01",
                "template": "COA-01",
                "lower": "98",
                "upper": "102",
                "factor": "1",
                "offset": "0",
                "places": 2,
            },
        )
        step("approver", standard, "activate_standard", password=password)
        moment = timezone.now()
        analyst = actor("analyst")
        selection = {"user_id": analyst.pk}
        for category, title in (
            ("qualification", "DEMO-M01 人员资格"),
            ("instrument", "演示分析设备"),
            ("reagent", "演示标准试剂"),
        ):
            resource = add(
                "manager",
                "resource",
                {
                    "title": title,
                    "category": category,
                    "valid_until": (moment + timedelta(days=30)).isoformat(),
                    "user_id": analyst.pk,
                    "method": "DEMO-M01",
                },
            )
            selection[category] = str(resource.id)
        for number, stage in enumerate(
            ("draft", "registered", "submitted", "hold", "report"), start=1
        ):
            record = add(
                "requester",
                "order",
                {
                    "title": f"合成物料检验委托 {number:02}",
                    "material": "合成物料 A",
                    "lot": f"DEMO-{number:02}",
                    "location": "演示采样室",
                    "scheduled_at": (moment - timedelta(hours=1)).isoformat(),
                    "sample_until": (moment + timedelta(days=1)).isoformat(),
                    "standard_ids": [str(standard.id)],
                },
            )
            if stage == "draft":
                continue
            step("requester", record, "submit_order")
            sampling = record.children.get(kind="sampling")
            step(
                "requester",
                sampling,
                "collect",
                collected_at=moment.isoformat(),
                quantity="50",
                unit="g",
                container="密封瓶",
            )
            sample = sampling.children.get(kind="sample")
            if stage == "registered":
                continue
            step(
                "custodian",
                sample,
                "receive",
                location="演示检验区",
                condition="容器完整，交接完成",
                acceptable=True,
            )
            test = sample.children.get(kind="test")
            step("manager", test, "assign", **selection)
            step("analyst", test, "start")
            step(
                "analyst",
                test,
                "record_qc",
                passed=stage != "hold",
                notes="合成质控结果",
            )
            step(
                "analyst",
                test,
                "submit_result",
                value="97.50" if stage == "hold" else "99.75",
                notes="合成原始记录",
            )
            if stage == "report":
                step("reviewer", test, "review_result", password=password)
                step("approver", test, "approve_result", password=password)
                batch = record.children.get(kind="batch")
                step("approver", batch, "conclude", password=password)
                report = batch.children.get(kind="report")
                step("approver", report, "publish_report", password=password)
        self.stdout.write(self.style.SUCCESS("Synthetic demonstration data created."))
