from datetime import timedelta
from io import BytesIO
from tempfile import TemporaryDirectory
import uuid

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import override_settings
from django.utils import timezone
from pypdf import PdfReader
from rest_framework.test import APIClient, APITestCase

from .models import (
    AuditEvent,
    ControlledRecord,
    KnowledgeChunk,
    Laboratory,
    Membership,
    Signature,
    SignatureRule,
    Station,
)
from .policy import ALL

PASSWORD = "Synthetic-test-account-324!"
STANDARD = {
    "title": "合成检验规格",
    "item": "含量测定",
    "method": "M-101",
    "unit": "%",
    "lower": "98",
    "upper": "102",
    "factor": "1",
    "offset": "0",
    "places": 2,
    "template": "COA-01",
}


@override_settings(DEMO=True, MODEL_URL="", EMBED_MODEL="", QDRANT_URL="")
class WorkflowTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.lab = Laboratory.objects.create(code="QC01", name="合成实验室", site="S1")
        cls.station = Station.objects.create(
            lab=cls.lab, code="WS01", name="检验工作站"
        )
        cls.users = {}
        for role in ALL:
            user = get_user_model().objects.create_user(
                role, password=PASSWORD, first_name=role
            )
            Membership.objects.create(
                user=user, lab=cls.lab, role=role, station=cls.station
            )
            cls.users[role] = user
        from .workflow import ACTIONS

        for group in ACTIONS.values():
            for action, spec in group.items():
                if spec.sign:
                    SignatureRule.objects.create(
                        lab=cls.lab,
                        action=action,
                        meaning=spec.label,
                        roles=[spec.roles[0]],
                        remark_required=spec.reason,
                    )

    def setUp(self):
        storage = TemporaryDirectory()
        self.addCleanup(storage.cleanup)
        config = override_settings(MEDIA_ROOT=storage.name)
        config.enable()
        self.addCleanup(config.disable)
        self.base = f"/api/v1/labs/{self.lab.id}/"

    def post(self, role, path, body, status=200, key=None, form=False):
        self.client.force_login(self.users[role])
        result = self.client.post(
            self.base + path,
            body,
            format="multipart" if form else "json",
            HTTP_IDEMPOTENCY_KEY=str(key or uuid.uuid4()),
        )
        self.assertEqual(result.status_code, status, result.content)
        return result.json()

    def action(self, role, record, action, status=200, **data):
        record.refresh_from_db()
        return self.post(
            role,
            f"record/{record.pk}/actions/{action}/",
            {"version": record.version, **data},
            status,
        )

    def create(self, role, kind, body):
        return ControlledRecord.objects.get(
            pk=self.post(role, f"records/{kind}/", body, 201)["id"]
        )

    def initialize_sample(self):
        standard = self.create("admin", "standard", STANDARD)
        self.action("approver", standard, "activate_standard", password=PASSWORD)
        instant = timezone.now()
        order = self.create(
            "requester",
            "order",
            {
                "title": "委托批次",
                "material": "合成物料",
                "lot": "QC-01",
                "location": "原料间",
                "standard_ids": [str(standard.pk)],
                "scheduled_at": (instant - timedelta(hours=1)).isoformat(),
                "sample_until": (instant + timedelta(hours=1)).isoformat(),
            },
        )
        self.action("requester", order, "submit_order")
        sampling = order.children.get(kind="sampling")
        self.action(
            "requester",
            sampling,
            "collect",
            quantity="25",
            unit="g",
            container="密封瓶",
            collected_at=instant.isoformat(),
        )
        return sampling.children.get(kind="sample"), order.children.get(kind="batch")

    def get_resources(self, valid=True):
        result = {}
        for kind in ("qualification", "instrument", "reagent"):
            until = timezone.now() + timedelta(
                days=10 if valid or kind != "instrument" else -1
            )
            data = {"title": kind, "category": kind, "valid_until": until.isoformat()}
            if kind == "qualification":
                data.update(user_id=self.users["analyst"].id, method="M-101")
            result[kind] = str(self.create("manager", "resource", data).pk)
        return {"user_id": self.users["analyst"].id, **result}

    def start_work(self):
        sample, batch = self.initialize_sample()
        self.action(
            "custodian",
            sample,
            "receive",
            condition="容器完好",
            location="检验区",
            acceptable=True,
        )
        test = sample.children.get(kind="test")
        self.action("manager", test, "assign", **self.get_resources())
        self.action("analyst", test, "start")
        return test, batch

    def test_end_to_end_with_pdf_and_withdrawal(self):
        test, batch = self.start_work()
        upload = SimpleUploadedFile("raw.txt", b"synthetic-data")
        test.refresh_from_db()
        self.post(
            "analyst",
            f"record/{test.id}/attachments/",
            {"file": upload, "version": str(test.version)},
            201,
            form=True,
        )
        self.action("analyst", test, "record_qc", passed=True, notes="质控通过")
        self.action(
            "analyst", test, "submit_result", value="100.125", notes="合成原始结果"
        )
        test.refresh_from_db()
        self.assertEqual(test.data["result"], "100.13")
        self.action("reviewer", test, "review_result", password=PASSWORD)
        self.action("approver", test, "approve_result", password=PASSWORD)
        self.action("approver", batch, "conclude", password=PASSWORD)
        report = batch.children.get(kind="report")
        self.action("approver", report, "publish_report", password=PASSWORD)
        call_command("run_jobs", once=True)
        file = report.files.get(purpose="report")
        published = self.client.get(self.base + f"files/{file.pk}/")
        self.assertEqual(published.status_code, 200)
        pdf = PdfReader(BytesIO(b"".join(published.streaming_content)))
        self.assertTrue(pdf.pages)
        self.assertIn("100.13", pdf.pages[0].extract_text())
        self.assertEqual(Signature.objects.filter(revision__record=report).count(), 1)
        self.action(
            "approver", report, "withdraw_report", password=PASSWORD, reason="报告改版"
        )
        self.client.force_login(self.users["requester"])
        self.assertEqual(
            self.client.get(self.base + f"files/{file.pk}/").status_code, 403
        )
        self.action("manager", report, "revise_report", reason="发布第二版")
        self.assertEqual(batch.children.filter(kind="report").count(), 2)
        audit = AuditEvent.objects.filter(
            object_id=str(test.pk), button_en="submit_result"
        ).get()
        self.assertEqual(audit.before["state"], "running")
        self.assertEqual(audit.after["data"]["result"], "100.13")
        self.assertEqual(audit.occurred_at.microsecond % 1000, 0)
        self.assertNotIn(PASSWORD, str(list(AuditEvent.objects.values())))

    def test_reject_expiration_and_different_person(self):
        sample, _ = self.initialize_sample()
        test = sample.children.get(kind="test")
        resource = self.get_resources(valid=False)
        self.action("custodian", sample, "reject", reason="容器异常")
        self.action("manager", test, "assign", 409, **resource)
        self.action(
            "approver",
            sample,
            "exception_receive",
            password=PASSWORD,
            reason="替换并核查",
        )
        self.action("manager", test, "assign", 400, **resource)
        valid = self.get_resources()
        self.action("manager", test, "assign", **valid)
        instrument = ControlledRecord.objects.get(pk=valid["instrument"])
        self.action("manager", instrument, "disable_resource", reason="临时停用")
        self.action("analyst", test, "start", 400)
        self.action("manager", test, "assign", **self.get_resources())
        self.action("analyst", test, "start")
        self.action("analyst", test, "record_qc", passed=True, notes="合格")
        self.action("analyst", test, "submit_result", value="100", notes="数值")
        Membership.objects.create(
            user=self.users["analyst"],
            lab=self.lab,
            role="reviewer",
            station=self.station,
        )
        self.action("analyst", test, "review_result", 403, password=PASSWORD)
        self.action("reviewer", test, "review_result", 403, password="wrong")

    def test_multiple_holds_immutable_result_and_stale_version(self):
        test, batch = self.start_work()
        self.action("analyst", test, "record_qc", passed=False, notes="对照异常")
        self.action("analyst", test, "submit_result", value="88", notes="首次读数")
        self.action("approver", batch, "conclude", 409, password=PASSWORD)
        self.action("analyst", test, "record_qc", passed=True, notes="复查符合")
        qc = test.holds.get(code="QC")
        self.action(
            "approver",
            test,
            "close_hold",
            hold_id=qc.id,
            password=PASSWORD,
            reason="确认复查",
        )
        self.action("reviewer", test, "review_result", 409, password=PASSWORD)
        self.action(
            "approver",
            test,
            "authorize_retest",
            reason="保留原值并复测",
            password=PASSWORD,
        )
        self.assertTrue(
            ControlledRecord.objects.filter(
                kind="test", data__retest_of=str(test.pk)
            ).exists()
        )
        test.refresh_from_db()
        stale = test.version
        self.action(
            "analyst",
            test,
            "correct_result",
            value="101",
            notes="录入复核",
            reason="记录修订",
        )
        self.post(
            "reviewer",
            f"record/{test.id}/actions/review_result/",
            {"version": stale, "password": PASSWORD},
            409,
        )
        self.action(
            "approver",
            test,
            "close_hold",
            hold_id=test.holds.get(code="OOS").id,
            password=PASSWORD,
            reason="调查完成",
        )
        self.action("reviewer", test, "review_result", 409, password=PASSWORD)
        self.action("reviewer", test, "review_audit", reason="审查完成")
        self.action("reviewer", test, "review_result", password=PASSWORD)
        self.assertEqual(
            list(test.entries.order_by("id").values_list("original", flat=True)),
            ["88", "101"],
        )
        with self.assertRaises(TypeError):
            test.entries.update(original="0")
        with self.assertRaises(TypeError):
            AuditEvent.objects.all().delete()

    def test_scoped_download_and_request_idempotency(self):
        other = Laboratory.objects.create(code="OTHER", name="外部实验室", site="S2")
        sample, _ = self.initialize_sample()
        self.client.force_login(self.users["custodian"])
        self.assertEqual(
            self.client.get(f"/api/v1/labs/{other.id}/record/{sample.id}/").status_code,
            404,
        )
        self.assertContains(
            self.client.get(self.base + f"record/{sample.id}/label/"), sample.code
        )
        key = uuid.uuid4()
        first = self.post("admin", "records/standard/", STANDARD, 201, key)
        second = self.post("admin", "records/standard/", STANDARD, 201, key)
        self.assertEqual(first, second)
        self.post("admin", "records/standard/", {**STANDARD, "upper": "110"}, 409, key)
        response = self.client.get(self.base + "audit/?format_csv=1")
        self.assertContains(response, "操作时刻（精确至毫秒）")

    def test_double_signatures_hold_action_until_second_signer(self):
        standard = self.create("admin", "standard", STANDARD)
        SignatureRule.objects.create(
            lab=self.lab,
            action="activate_standard",
            version=2,
            meaning="双人签署",
            roles=["approver", "approver"],
        )
        first = self.action(
            "approver", standard, "activate_standard", password=PASSWORD
        )
        self.assertTrue(first["pending_signature"])
        standard.refresh_from_db()
        self.assertEqual(standard.state, "draft")
        self.action("approver", standard, "activate_standard", 403, password=PASSWORD)
        second = get_user_model().objects.create_user("second", password=PASSWORD)
        Membership.objects.create(
            user=second, role="approver", lab=self.lab, station=self.station
        )
        self.users = {**self.users, "approver": second}
        self.action("approver", standard, "activate_standard", password=PASSWORD)
        self.assertEqual(Signature.objects.filter(revision__record=standard).count(), 2)

    def test_knowledge_requires_release_reader_and_live_reference(self):
        doc = self.post(
            "admin",
            "knowledge/",
            {
                "title": "示例 SOP",
                "category": "sop",
                "roles": ["analyst"],
                "file": SimpleUploadedFile(
                    "demo.txt", "样品接收必须核对容器。".encode()
                ),
            },
            201,
            form=True,
        )
        chunk = KnowledgeChunk.objects.get(version_id=doc["id"])
        self.assertEqual(
            self.post("analyst", "knowledge/ask/", {"question": "样品接收"})["mode"],
            "empty",
        )
        self.post(
            "approver", f"knowledge/versions/{doc['id']}/publish/", {"version": 1}
        )
        self.assertEqual(
            self.post("analyst", "knowledge/ask/", {"question": "样品接收"})["mode"],
            "search",
        )
        self.assertEqual(
            self.client.get(self.base + f"knowledge/citations/{chunk.pk}/").status_code,
            200,
        )
        self.assertEqual(
            self.post("requester", "knowledge/ask/", {"question": "样品接收"})["mode"],
            "empty",
        )
        self.post(
            "approver", f"knowledge/versions/{doc['id']}/withdraw/", {"version": 1}
        )
        self.client.force_login(self.users["analyst"])
        self.assertEqual(
            self.client.get(self.base + f"knowledge/citations/{chunk.pk}/").status_code,
            404,
        )

    def test_session_requires_csrf(self):
        client = APIClient(enforce_csrf_checks=True)
        client.get("/api/v1/session/")
        self.assertEqual(
            client.post(
                "/api/v1/session/",
                {"username": "analyst", "password": PASSWORD},
                format="json",
            ).status_code,
            403,
        )
        token = client.cookies["csrftoken"].value
        result = client.post(
            "/api/v1/session/",
            {"username": "analyst", "password": PASSWORD},
            format="json",
            HTTP_X_CSRFTOKEN=token,
        )
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()["user"]["username"], "analyst")
