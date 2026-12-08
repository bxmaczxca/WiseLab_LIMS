from concurrent.futures import ThreadPoolExecutor
from importlib import import_module
from threading import Barrier
import uuid

from django.contrib.auth import get_user_model
from django.db import DatabaseError, connection, connections, transaction
from django.test import TransactionTestCase

from .actions import lookup, once, perform
from .models import AuditEvent, ControlledRecord, Laboratory, Membership, Station
from .workflow import Conflict, digest, new


class MySqlConcurrencyTests(TransactionTestCase):
    def setUp(self):
        if connection.vendor != "mysql" or not connection.settings_dict[
            "NAME"
        ].startswith("test_"):
            self.skipTest("Requires an isolated MySQL/InnoDB test database.")
        self.lab = Laboratory.objects.create(
            code="LOCKS", name="隔离测试", site="测试站点"
        )
        station = Station.objects.create(lab=self.lab, code="LOCK-1", name="测试工作站")
        self.first, self.second = [
            get_user_model().objects.create_user(name)
            for name in ("custodian-one", "custodian-two")
        ]
        for actor in (self.first, self.second):
            Membership.objects.create(
                user=actor, lab=self.lab, role="custodian", station=station
            )
        self.sample = new(
            self.first,
            self.lab,
            "sample",
            "并发分样",
            {"quantity": "10", "unit": "g"},
            uuid.uuid4(),
            state="received",
        )

    def _fixture_teardown(self):
        # MySQL's Django test teardown uses DELETE, so replay the exact migrations
        # around its fixture flush on the temporary test database only.
        if connection.vendor != "mysql" or not connection.settings_dict[
            "NAME"
        ].startswith("test_"):
            return super()._fixture_teardown()
        migration = import_module("lab.migrations.0002_append_only")
        with connection.schema_editor(atomic=False) as editor:
            migration.remove_protection(None, editor)
        try:
            super()._fixture_teardown()
        finally:
            with connection.schema_editor(atomic=False) as editor:
                migration.protect(None, editor)

    def test_competing_split_can_only_commit_one_snapshot(self):
        gate = Barrier(2, timeout=8)
        specimen = self.sample.pk
        lab_id = self.lab.pk

        def split(actor_id):
            try:
                actor = get_user_model().objects.get(pk=actor_id)
                lab = Laboratory.objects.get(pk=lab_id)
                payload = {"version": 1, "quantity": "7", "title": "子样"}
                gate.wait()
                once(
                    actor,
                    str(uuid.uuid4()),
                    digest(payload),
                    lambda key: perform(
                        actor,
                        lookup(actor, lab, specimen, lock=True),
                        "split",
                        payload,
                        key,
                    ),
                )
                return "committed"
            except Conflict:
                return "stale"
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as executor:
            outcomes = list(executor.map(split, [self.first.pk, self.second.pk]))
        self.assertCountEqual(outcomes, ["committed", "stale"])
        self.sample.refresh_from_db()
        self.assertEqual(self.sample.data["quantity"], "3")
        self.assertEqual(ControlledRecord.objects.filter(parent=self.sample).count(), 1)

    def test_database_rejects_direct_audit_changes(self):
        pk = AuditEvent.objects.get(object_id=str(self.sample.pk)).pk
        with (
            self.assertRaisesMessage(DatabaseError, "WiseLab append-only record"),
            transaction.atomic(),
            connection.cursor() as cursor,
        ):
            cursor.execute(
                "UPDATE lab_auditevent SET reason=%s WHERE id=%s", ["not applied", pk]
            )
        self.assertEqual(AuditEvent.objects.get(pk=pk).reason, "")
