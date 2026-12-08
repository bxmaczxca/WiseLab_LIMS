from copy import deepcopy
from datetime import timedelta
from decimal import Decimal
import uuid

from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework.exceptions import NotFound, ValidationError

from .models import ControlledRecord, Job, Receipt, ResultEntry
from .policy import record_scope, require
from .workflow import (
    ACTIONS,
    CREATORS,
    Conflict,
    active_holds,
    change,
    date_value,
    decimal,
    finish_test,
    log,
    new,
    related,
    required,
    resource_data,
    sign,
    snapshot,
    standard_data,
)


def lookup(actor, lab, record_id, lock=False):
    qs = ControlledRecord.objects.filter(pk=record_id, lab=lab)
    if lock:
        qs = qs.select_for_update()
    record = qs.first()
    if (
        not record
        or not record_scope(actor, lab.id, record.kind, ControlledRecord.objects.all())
        .filter(pk=record_id)
        .exists()
    ):
        raise NotFound("记录不存在或不可访问。")
    return record


def once(actor, key, fingerprint, callback):
    try:
        key = uuid.UUID(key or "")
    except (ValueError, TypeError):
        raise ValidationError("请提供 UUID 格式的 Idempotency-Key。")
    with transaction.atomic():
        get_user_model().objects.select_for_update().only("pk").get(pk=actor.pk)
        existing = Receipt.objects.filter(actor=actor, key=key).first()
        if existing:
            if existing.fingerprint != fingerprint:
                raise Conflict("此请求编号已经用于其他内容。")
            return existing.result
        response = callback(key)
        Receipt.objects.create(
            actor=actor, key=key, fingerprint=fingerprint, result=response
        )
        return response


def create(actor, lab, kind, payload, req):
    require(actor, lab.id, set(CREATORS.get(kind, ())))
    title = required(payload, "title")
    state = "draft"
    if kind == "standard":
        values = standard_data(payload)
    elif kind == "resource":
        values = resource_data(actor, lab, payload)
        state = "active"
    else:
        standards = payload.get("standard_ids")
        if (
            not isinstance(standards, list)
            or not 1 <= len(standards) <= 30
            or not all(isinstance(i, str) for i in standards)
        ):
            raise ValidationError("请选择 1–30 个必检标准。")
        if len(set(standards)) != len(standards):
            raise ValidationError("必检项目重复。")
        scheduled = date_value(payload, "scheduled_at")
        until = date_value(payload, "sample_until")
        if until < scheduled:
            raise ValidationError("采样截止时间不得早于计划时间。")
        count = payload.get("sample_count", 1)
        if type(count) is not int or not 1 <= count <= 20:
            raise ValidationError("样品数量须为 1–20。")
        values = {
            "sample_count": count,
            "lot": required(payload, "lot", 80),
            "material": required(payload, "material"),
            "standard_ids": standards,
            "scheduled_at": scheduled.isoformat(),
            "sample_until": until.isoformat(),
            "location": required(payload, "location"),
        }
    record = new(actor, lab, kind, title, values, req, state=state)
    return {"id": str(record.id), "version": 1}


def submit_order(actor, order, req):
    data = order.data
    standards = [
        related(order.lab_id, "standard", identifier, "active", lock=True)
        for identifier in sorted(data["standard_ids"])
    ]
    if (
        len(
            {
                (
                    s.data["template"],
                    s.data.get("report_title", ""),
                    s.data.get("report_note", ""),
                )
                for s in standards
            }
        )
        != 1
    ):
        raise ValidationError("同一委托的标准须采用相同报告模板与标注。")
    if len({standard.data["item"] for standard in standards}) != len(standards):
        raise ValidationError("同一必检项目只允许一个有效规格。")
    frozen = [
        {"id": str(s.id), "code": s.code, "version": s.version, **s.data}
        for s in standards
    ]
    batch = new(
        actor,
        order.lab,
        "batch",
        data["lot"],
        {
            "lot": data["lot"],
            "material": data["material"],
            "required_count": len(frozen) * data.get("sample_count", 1),
        },
        req,
        state="open",
        parent=order,
    )
    sampling_ids = []
    count = data.get("sample_count", 1)
    for number in range(1, count + 1):
        name = (
            data["material"]
            if count == 1
            else f"{data['material'][:163]} · 样品 {number}"
        )
        sampling = new(
            actor,
            order.lab,
            "sampling",
            name,
            {
                "location": data["location"],
                "scheduled_at": data["scheduled_at"],
                "sample_until": data["sample_until"],
                "batch_id": str(batch.id),
                "standards": frozen,
            },
            req,
            state="planned",
            parent=order,
        )
        sampling_ids.append(str(sampling.pk))
    order.data.update(
        standards=frozen, batch_id=str(batch.id), sampling_ids=sampling_ids
    )
    order.state = "submitted"


def finish_sampling(actor, record, key, payload, reason, req):
    if key == "reschedule":
        start, end = (
            date_value(payload, "scheduled_at"),
            date_value(payload, "sample_until"),
        )
        if end < start:
            raise ValidationError("采样截止时间不得早于计划时间。")
        record.data.update(
            scheduled_at=start.isoformat(),
            sample_until=end.isoformat(),
            reschedule_reason=reason,
        )
        return
    quantity = decimal(payload.get("quantity"), "quantity")
    if quantity <= 0:
        raise ValidationError("采样数量须大于零。")
    collected = date_value(payload, "collected_at")
    if collected > timezone.now() + timedelta(minutes=5):
        raise ValidationError("采样时间不能在未来。")
    if (
        not parse_datetime(record.data["scheduled_at"])
        <= collected
        <= parse_datetime(record.data["sample_until"])
        and not reason
    ):
        raise ValidationError({"reason": "超出采样时间窗时须填写原因。"})
    sample = new(
        actor,
        record.lab,
        "sample",
        record.title,
        {
            "batch_id": record.data["batch_id"],
            "quantity": str(quantity),
            "unit": required(payload, "unit", 32),
            "location": record.data["location"],
            "container": required(payload, "container"),
            "collected_at": collected.isoformat(),
        },
        req,
        state="registered",
        parent=record,
    )
    for standard in record.data["standards"]:
        new(
            actor,
            record.lab,
            "test",
            standard["item"],
            {
                "standard": standard,
                "batch_id": record.data["batch_id"],
            },
            req,
            state="pending",
            parent=sample,
        )
    record.data.update(
        sample_id=str(sample.id),
        collected_at=collected.isoformat(),
        exception_reason=reason,
    )
    record.state = "collected"


def finish_sample(actor, record, key, payload, reason, req):
    data = record.data
    if key in {"receive", "reject", "exception_receive"}:
        if key == "receive":
            data["condition"] = required(payload, "condition", 500)
            data["location"] = required(payload, "location")
            if payload.get("acceptable") is not True:
                raise ValidationError("请核实数量、外观、容器及交接条件后接收。")
        party = "rejected_by" if key == "reject" else "received_by"
        data.update({party: actor.id, "receipt_reason": reason})
        record.state = "rejected" if key == "reject" else "received"
    elif key == "reprint":
        copies = payload.get("copies")
        if type(copies) is not int or not 1 <= copies <= 10:
            raise ValidationError("标签份数须为 1–10。")
        data.update(label_copies=copies, last_reprint_reason=reason)
    elif key in {"split", "composite"}:
        sources = [record]
        if key == "composite":
            other = related(
                record.lab_id,
                "sample",
                payload.get("other_sample"),
                "received",
                lock=True,
            )
            if other.pk == record.pk or any(
                str(r.pk) in (s.data.get("lineage") or [])
                for r, s in [(record, other), (other, record)]
            ):
                raise ValidationError("请选择独立来源样品。")
            if (
                other.data["unit"] != data["unit"]
                or other.data["batch_id"] != data["batch_id"]
            ):
                raise ValidationError("合并样品须来自同一批次且计量单位一致。")
            sources.append(other)
        lineage = sorted(
            {str(source.pk) for source in sources}
            | {
                ancestor
                for source in sources
                for ancestor in source.data.get("lineage", [])
            }
        )
        total = decimal(payload.get("quantity"), "quantity")
        amounts = (
            [total]
            if len(sources) == 1
            else [total, decimal(payload.get("other_quantity"), "other_quantity")]
        )
        for source, amount in zip(sources, amounts):
            balance = Decimal(source.data["quantity"])
            if amount <= 0 or amount > balance:
                raise ValidationError("分取数量须大于零且不能超过余量。")
            prior = deepcopy(snapshot(source))
            source.data["quantity"] = str(balance - amount)
            if source.pk != record.pk:
                change(actor, source, req, key, "合并取样扣减", prior)
        child = new(
            actor,
            record.lab,
            "sample",
            required(payload, "title"),
            {
                **data,
                "quantity": str(sum(amounts)),
                "lineage": lineage,
                "source_quantities": [
                    {"id": str(source.pk), "quantity": str(amount)}
                    for source, amount in zip(sources, amounts)
                ],
            },
            req,
            state="received",
            parent=record,
        )
        data["last_child_id"] = str(child.pk)
    elif key == "transfer":
        if data.get("pending_transfer"):
            raise Conflict("已有待确认的交接。")
        data["pending_transfer"] = {
            "to": required(payload, "location"),
            "by": actor.id,
            "from": data["location"],
        }
    elif key == "confirm_transfer":
        transfer = data.get("pending_transfer")
        if not transfer or transfer["by"] == actor.id:
            raise ValidationError("交接须由另一位样品管理员确认。")
        data.update(
            location=transfer["to"], last_transfer={**transfer, "received_by": actor.id}
        )
        data.pop("pending_transfer")
    elif key == "retain":
        if data.get("pending_transfer") or decimal(data["quantity"]) <= 0:
            raise Conflict("须先完成交接且保有剩余样品。")
        data.update(
            retain_until=date_value(payload, "retain_until").isoformat(),
            retained_by=actor.id,
        )
        record.state = "retained"
    elif key == "dispose":
        root = record
        while root.parent_id and root.parent.kind == "sample":
            root = root.parent
        tests = list(root.children.filter(kind="test"))
        completed = all(
            test.state == "approved" and not active_holds(test).exists()
            for test in tests
        )
        if parse_datetime(data["retain_until"]) > timezone.now() or not completed:
            raise Conflict("留样未到期或仍有关联检验待批准/处置。")
        if decimal(data["quantity"]) <= 0:
            raise Conflict("样品无可处置余量。")
        data.update(
            disposal_reason=reason, disposed_quantity=data["quantity"], quantity="0"
        )
        record.state = "disposed"


def conclude(actor, record, req):
    tests = list(
        ControlledRecord.objects.filter(
            lab=record.lab, kind="test", data__batch_id=str(record.id)
        ).order_by("id")
    )
    original = [test for test in tests if not test.data.get("retest_of")]
    if len(original) != record.data["required_count"] or any(
        test.state != "approved" or active_holds(test).exists() for test in tests
    ):
        raise Conflict("必检结果或关联复测尚未全部批准。")
    rows = []
    for test in original:
        selected = test.data.get("adopted") or test.data
        rows.append(
            {
                "id": str(test.id),
                "version": test.version,
                "sample": test.parent.code,
                "item": test.title,
                "value": selected["result"],
                "unit": test.data["standard"]["unit"],
                "method": test.data["standard"]["method"],
                "standard": test.data["standard"]["code"],
                "standard_version": test.data["standard"]["version"],
                "disposition": selected["disposition"],
                "adopted": test.data.get("adopted"),
                "template": test.data["standard"]["template"],
                "report_title": test.data["standard"].get("report_title", ""),
                "report_note": test.data["standard"].get("report_note", ""),
            }
        )
    record.data.update(
        conclusion="pass" if all(r["disposition"] == "pass" for r in rows) else "fail",
        results=rows,
    )
    record.state = "concluded"
    reports = record.children.filter(kind="report")
    if not reports.exists():
        new(
            actor,
            record.lab,
            "report",
            record.title,
            {
                "edition": 1,
                "result_snapshot": rows,
                "conclusion": record.data["conclusion"],
                "material": record.data["material"],
                "lot": record.data["lot"],
                "batch_revision": record.version + 1,
            },
            req,
            parent=record,
        )


def finish_report(actor, record, key, reason, req):
    batch = related(record.lab_id, "batch", record.parent_id, lock=True)
    if key == "publish_report":
        if batch.state != "concluded" or record.data.get("supersession_required"):
            raise Conflict("批次结论已失效，请完成复核与报告修订。")
        record.state = "published"
    elif key == "withdraw_report":
        record.data["withdrawn_reason"] = reason
        record.state = "withdrawn"
    elif key == "revise_report":
        if record.state == "draft" and not record.data.get("supersession_required"):
            raise Conflict("该报告草稿已是当前版本。")
        if batch.state != "concluded" or record.data.get("superseded_by"):
            raise Conflict("请完成批次结论，且每版只能创建一次修订。")
        next_report = new(
            actor,
            record.lab,
            "report",
            record.title,
            {
                "edition": record.data["edition"] + 1,
                "result_snapshot": batch.data["results"],
                "conclusion": batch.data["conclusion"],
                "material": batch.data["material"],
                "lot": batch.data["lot"],
                "supersedes": str(record.id),
                "batch_revision": batch.version,
            },
            req,
            parent=batch,
        )
        record.data["superseded_by"] = str(next_report.id)
        record.state = "withdrawn"


def perform(actor, record, key, payload, req):
    spec = ACTIONS.get(record.kind, {}).get(key)
    if not spec:
        raise NotFound("业务动作不存在。")
    require(actor, record.lab_id, set(spec.roles))
    if type(payload.get("version")) is not int or payload["version"] != record.version:
        raise Conflict()
    if record.state not in spec.states:
        raise Conflict("当前状态不能执行此动作。")
    if "analyst" in spec.roles and record.assigned_to_id != actor.id:
        raise ValidationError("只有当前指派的分析员可以执行。")
    reason = (
        required(payload, "reason", 500) if spec.reason else payload.get("reason", "")
    )
    if not isinstance(reason, str) or len(reason) > 500:
        raise ValidationError("备注最多 500 字符。")
    signature = None
    old = deepcopy(snapshot(record))
    if spec.sign:
        signature, complete, intent = sign(actor, record, key, spec, payload, reason)
        log(
            actor,
            record.lab,
            record.kind,
            record.id,
            record.version,
            record.code,
            f"{key}_sign",
            spec.label,
            req,
            after={
                "position": signature.position,
                "intent": intent,
                "signature_id": signature.id,
            },
            signed=True,
            reason=reason,
            operation="签署",
        )
        if not complete:
            return {
                "id": str(record.id),
                "version": record.version,
                "pending_signature": True,
            }
    result = None
    if record.kind == "order":
        submit_order(actor, record, req)
    elif record.kind == "sampling":
        finish_sampling(actor, record, key, payload, reason, req)
    elif record.kind == "sample":
        finish_sample(actor, record, key, payload, reason, req)
    elif record.kind == "test":
        result = finish_test(actor, record, key, payload, reason, req)
    elif record.kind == "batch":
        conclude(actor, record, req)
    elif record.kind == "report":
        finish_report(actor, record, key, reason, req)
    elif record.kind == "standard":
        if key == "activate_standard":
            if previous_id := record.data.get("supersedes"):
                previous = related(record.lab_id, "standard", previous_id, lock=True)
                if previous.data.get("activated_successor"):
                    raise Conflict("此标准版本已被替代。")
                before = deepcopy(snapshot(previous))
                previous.state = "retired"
                previous.data["activated_successor"] = str(record.id)
                change(
                    actor,
                    previous,
                    req,
                    "supersede",
                    "启用修订版并停用旧标准",
                    before,
                    signed=True,
                )
            record.state = "active"
        elif key == "retire_standard":
            record.state = "retired"
        else:
            revised = new(
                actor,
                record.lab,
                "standard",
                record.title,
                {
                    **standard_data(payload),
                    "supersedes": str(record.id),
                    "revision_reason": reason,
                },
                req,
            )
            record.data["latest_revision_id"] = str(revised.id)
    elif record.kind == "resource":
        if key == "renew_resource":
            record.data["valid_until"] = date_value(payload, "valid_until").isoformat()
        else:
            record.state = "disabled"
    rev = change(
        actor, record, req, key, spec.label, old, reason=reason, signed=bool(signature)
    )
    if result:
        raw, calculated, disposition = result
        ResultEntry.objects.create(
            record=record,
            revision=rev,
            actor=actor,
            original=raw,
            calculated=calculated,
            unit=record.data["standard"]["unit"],
            disposition=disposition,
            reason=reason,
            previous=record.entries.order_by("-id").first(),
        )
    if key == "publish_report":
        Job.objects.create(record=record, version=record.version, kind="report")
    return {"id": str(record.id), "version": record.version, "state": record.state}
