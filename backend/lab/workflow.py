from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import hashlib
import json
import uuid

from django.contrib.auth import get_user_model
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework.exceptions import APIException, PermissionDenied, ValidationError

from .models import (
    AuditEvent,
    ControlledRecord,
    Hold,
    Revision,
    Signature,
    SignatureRule,
)
from .policy import (
    ADMIN,
    ANALYST,
    APPROVER,
    CUSTODIAN,
    MANAGER,
    REQUESTER,
    REVIEWER,
    effective_roles,
    require,
    station_for,
)

KIND = {
    "order": "委托",
    "sampling": "采样",
    "sample": "样品",
    "test": "检验",
    "batch": "批次",
    "report": "COA",
    "standard": "标准",
    "resource": "资源",
    "knowledge": "知识库",
    "membership": "用户权限",
    "signature": "签名规则",
}


class Conflict(APIException):
    status_code = 409
    default_detail = "记录已更新，请刷新后再操作。"


@dataclass(frozen=True)
class Action:
    label: str
    states: tuple
    roles: tuple
    sign: bool = False
    reason: bool = False


ACTIONS = {
    "order": {"submit_order": Action("提交委托", ("draft",), (REQUESTER, MANAGER))},
    "sampling": {
        "collect": Action("记录采样", ("planned",), (REQUESTER, CUSTODIAN)),
        "reschedule": Action("调整采样计划", ("planned",), (MANAGER,), reason=True),
    },
    "sample": {
        "receive": Action("接收样品", ("registered",), (CUSTODIAN,)),
        "reject": Action("拒收样品", ("registered",), (CUSTODIAN,), reason=True),
        "exception_receive": Action("特批接收", ("rejected",), (APPROVER,), True, True),
        "reprint": Action(
            "重打标签", ("registered", "received"), (CUSTODIAN,), reason=True
        ),
        "split": Action("分样", ("received",), (CUSTODIAN,)),
        "composite": Action("合并样品", ("received",), (CUSTODIAN,)),
        "transfer": Action("交出样品", ("received",), (CUSTODIAN,)),
        "confirm_transfer": Action("确认接收", ("received",), (CUSTODIAN,)),
        "retain": Action("转入留样", ("received",), (CUSTODIAN,)),
        "dispose": Action("批准销毁", ("retained",), (APPROVER,), True, True),
    },
    "test": {
        "assign": Action("派工", ("pending", "assigned"), (MANAGER,)),
        "start": Action("开始检验", ("assigned",), (ANALYST,)),
        "submit_result": Action("提交结果", ("running",), (ANALYST,)),
        "correct_result": Action(
            "更正结果", ("submitted", "reviewed", "approved"), (ANALYST,), reason=True
        ),
        "record_qc": Action("记录质控", ("running", "submitted"), (ANALYST,)),
        "open_hold": Action(
            "开启调查",
            ("running", "submitted", "reviewed"),
            (ANALYST, REVIEWER, APPROVER),
            reason=True,
        ),
        "close_hold": Action(
            "批准关闭调查",
            ("running", "submitted", "reviewed"),
            (APPROVER,),
            True,
            True,
        ),
        "authorize_retest": Action(
            "授权复测", ("submitted", "reviewed"), (APPROVER,), True, True
        ),
        "adopt_retest": Action(
            "采用复测结果", ("submitted", "reviewed"), (APPROVER,), True, True
        ),
        "review_audit": Action(
            "审查变更记录", ("submitted",), (REVIEWER,), reason=True
        ),
        "review_result": Action("复核结果", ("submitted",), (REVIEWER,), True),
        "approve_result": Action("批准结果", ("reviewed",), (APPROVER,), True),
    },
    "batch": {
        "conclude": Action("批准批次检验结论", ("open", "reopened"), (APPROVER,), True)
    },
    "report": {
        "publish_report": Action("发布 COA", ("draft",), (APPROVER,), True),
        "withdraw_report": Action("撤回 COA", ("published",), (APPROVER,), True, True),
        "revise_report": Action(
            "创建修订版", ("withdrawn", "draft"), (MANAGER, APPROVER), reason=True
        ),
    },
    "standard": {
        "activate_standard": Action("批准并生效", ("draft",), (APPROVER,), True),
        "retire_standard": Action("批准停用", ("active",), (APPROVER,), True, True),
        "revise_standard": Action(
            "创建标准修订", ("active", "retired"), (ADMIN,), reason=True
        ),
    },
    "resource": {
        "renew_resource": Action(
            "更新有效期", ("active",), (MANAGER, ADMIN), reason=True
        ),
        "disable_resource": Action(
            "停用资源", ("active",), (MANAGER, ADMIN), reason=True
        ),
    },
}
CREATORS = {
    "order": (REQUESTER, MANAGER),
    "standard": (ADMIN,),
    "resource": (MANAGER, ADMIN),
}


def digest(value):
    return hashlib.sha256(
        json.dumps(
            value, sort_keys=True, ensure_ascii=False, separators=(",", ":")
        ).encode()
    ).hexdigest()


def required(data, key, max_len=180):
    value = data.get(key)
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > max_len:
        raise ValidationError({key: f"请填写有效内容（最多 {max_len} 字符）。"})
    return value.strip()


def decimal(value, name="value"):
    try:
        number = Decimal(str(value))
        if (
            not number.is_finite()
            or abs(number) > Decimal("1e12")
            or number.as_tuple().exponent < -10
        ):
            raise InvalidOperation
        return number
    except (InvalidOperation, ValueError, TypeError):
        raise ValidationError({name: "请输入有效的十进制数值（最多 10 位小数）。"})


def date_value(data, name):
    value = parse_datetime(required(data, name, 50))
    if not value or timezone.is_naive(value):
        raise ValidationError({name: "请提供包含时区的时间。"})
    return value


def snapshot(record):
    return {
        "code": record.code,
        "title": record.title,
        "state": record.state,
        "parent_id": str(record.parent_id) if record.parent_id else None,
        "assigned_to": record.assigned_to_id,
        "data": record.data,
    }


def revision(record):
    content = snapshot(record)
    return Revision.objects.create(
        record=record, version=record.version, content=content, digest=digest(content)
    )


def log(
    actor,
    lab,
    kind,
    object_id,
    version,
    code,
    action,
    label,
    request_id,
    *,
    before=None,
    after=None,
    reason="",
    signed=False,
    operation="业务操作",
):
    station = station_for(actor, lab.id)
    occurred = timezone.now()
    return AuditEvent.objects.create(
        actor=actor,
        lab=lab,
        actor_name=actor.get_full_name() or actor.get_username(),
        object_class=KIND[kind],
        object_id=str(object_id),
        object_version=version,
        object_key=code,
        method=label,
        operation_type=operation,
        station_code=station.code,
        station_name=station.name,
        occurred_at=occurred.replace(microsecond=(occurred.microsecond // 1000) * 1000),
        page_en=kind,
        page_zh=KIND[kind],
        button_en=action,
        button_zh=label,
        before=before or {},
        after=after or {},
        reason=reason,
        signed=signed,
        request_id=request_id,
    )


def new(actor, lab, kind, title, data, request_id, *, state="draft", parent=None):
    record = ControlledRecord.objects.create(
        lab=lab,
        kind=kind,
        title=title,
        data=data,
        state=state,
        parent=parent,
        created_by=actor,
        code=f"{kind.upper()}-{timezone.localdate():%y%m%d}-{uuid.uuid4().hex[:10].upper()}",
    )
    revision(record)
    log(
        actor,
        lab,
        kind,
        record.id,
        1,
        record.code,
        "create",
        "创建记录",
        request_id,
        after=snapshot(record),
        operation="新增",
    )
    return record


def related(lab_id, kind, pk, state=None, lock=False):
    try:
        qs = ControlledRecord.objects.filter(kind=kind, lab_id=lab_id)
        if lock:
            qs = qs.select_for_update()
        record = qs.get(pk=uuid.UUID(str(pk)))
    except (ValueError, TypeError, ControlledRecord.DoesNotExist):
        raise ValidationError("关联记录无效或超出实验室范围。")
    if state and record.state != state:
        raise ValidationError("关联记录当前状态不可用。")
    return record


def action_items(actor, record):
    roles = effective_roles(actor, record.lab_id)
    items = []
    for key, spec in ACTIONS.get(record.kind, {}).items():
        if record.state not in spec.states or not roles.intersection(spec.roles):
            continue
        if (
            key == "revise_report"
            and record.state == "draft"
            and not record.data.get("supersession_required")
        ):
            continue
        if ANALYST in spec.roles and record.assigned_to_id != actor.id:
            continue
        rule = signature_rule(record, key) if spec.sign else None
        items.append(
            {
                "key": key,
                "label": spec.label,
                "signed": spec.sign,
                "reason": spec.reason or bool(rule and rule.remark_required),
            }
        )
    return items


def signature_rule(record, key):
    return (
        SignatureRule.objects.filter(lab_id=record.lab_id, action=key)
        .order_by("-version")
        .first()
    )


def sign(actor, record, key, spec, payload, reason):
    rule = signature_rule(record, key)
    current = record.revisions.get(version=record.version)
    prior = list(
        Signature.objects.filter(revision=current, action=key).order_by("position")
    )
    # A new rule affects new signing chains. The current chain retains the rule bound to its first signature.
    if prior:
        rule = SignatureRule.objects.get(
            lab_id=record.lab_id, action=key, version=prior[0].rule_version
        )
    if not rule or not rule.enabled:
        raise Conflict("该动作缺少已启用的签名规则。")
    if rule.remark_required and not reason:
        raise ValidationError({"reason": "签名备注为必填项。"})
    if prior and (reason != prior[0].remark):
        raise ValidationError({"reason": "后续签署必须确认相同的业务备注。"})
    position = len(prior)
    if position >= len(rule.roles):
        raise Conflict("此版本已完成签署。")
    require(actor, record.lab_id, {rule.roles[position]})
    password = payload.get("password")
    if (
        not isinstance(password, str)
        or len(password) > 256
        or not actor.check_password(password)
    ):
        raise PermissionDenied("签署身份验证失败。")
    if any(item.signer_id == actor.id for item in prior):
        raise PermissionDenied("同一人不能重复签署同一步骤。")
    if record.kind == "test" and key in {"review_result", "approve_result"}:
        disallowed = {record.assigned_to_id, record.data.get("entered_by")}
        if key == "approve_result":
            disallowed.add(record.data.get("reviewed_by"))
        if actor.id in disallowed:
            raise PermissionDenied("录入、复核和批准须由不同人员执行。")
    if (
        record.kind == "standard"
        and key == "activate_standard"
        and actor.id == record.created_by_id
    ):
        raise PermissionDenied("编制人与批准人须分离。")
    if (
        record.kind == "sample"
        and key in {"exception_receive", "dispose"}
        and actor.id
        in {
            record.data.get("received_by"),
            record.data.get("retained_by"),
            record.data.get("rejected_by"),
        }
    ):
        raise PermissionDenied("申请与批准须由不同人员执行。")
    intent = digest({k: v for k, v in payload.items() if k != "password"})
    if (
        prior
        and not AuditEvent.objects.filter(
            lab_id=record.lab_id,
            object_id=str(record.id),
            object_version=record.version,
            button_en=key + "_sign",
            after__intent=intent,
        ).exists()
    ):
        raise Conflict("签署内容与首位签署人确认的内容不同。")
    signature = Signature.objects.create(
        revision=current,
        signer=actor,
        signer_name=actor.get_full_name() or actor.get_username(),
        action=key,
        meaning=rule.meaning,
        rule_version=rule.version,
        position=position + 1,
        remark=reason,
        digest=digest(
            {
                "revision": current.digest,
                "intent": intent,
                "action": key,
                "step": position + 1,
                "rule": rule.version,
                "signer": actor.pk,
            }
        ),
    )
    return signature, position + 1 == len(rule.roles), intent


def active_holds(test):
    return test.holds.filter(closed_at__isnull=True)


def set_hold(test, code, reason):
    if not active_holds(test).filter(code=code).exists():
        Hold.objects.create(test=test, code=code, reason=reason)


def standard_data(payload):
    lower = decimal(payload.get("lower"), "lower")
    upper = decimal(payload.get("upper"), "upper")
    factor = decimal(payload.get("factor"), "factor")
    offset = decimal(payload.get("offset", "0"), "offset")
    places = payload.get("places", 2)
    if type(places) is not int or not 0 <= places <= 6 or lower > upper:
        raise ValidationError("规格上下限或显示精度无效。")
    unit = required(payload, "unit", 32)
    basis = payload.get("basis", "rounded")
    if basis not in {"raw", "rounded"}:
        raise ValidationError("判定依据无效。")
    report_details = {}
    for key, max_size in (("report_title", 120), ("report_note", 500)):
        value = payload.get(key) or ""
        if not isinstance(value, str) or len(value) > max_size:
            raise ValidationError({key: "报告标注内容无效。"})
        report_details[key] = value.strip()
    return {
        **report_details,
        "item": required(payload, "item"),
        "method": required(payload, "method"),
        "unit": unit,
        "lower": str(lower),
        "upper": str(upper),
        "factor": str(factor),
        "offset": str(offset),
        "places": places,
        "basis": basis,
        "template": required(payload, "template", 160),
    }


def resource_data(actor, lab, payload):
    category = payload.get("category")
    if category not in {"qualification", "instrument", "reagent"}:
        raise ValidationError("资源类型无效。")
    until = date_value(payload, "valid_until")
    result = {"category": category, "valid_until": until.isoformat()}
    if category == "qualification":
        user_id = payload.get("user_id")
        if type(user_id) is not int or ANALYST not in effective_roles(
            get_user_model()(pk=user_id), lab.id
        ):
            raise ValidationError("请选择本实验室有效分析员。")
        result.update(user_id=user_id, method=required(payload, "method"))
    return result


def resources(test, analyst, data):
    items = {}
    for key in ("qualification", "instrument", "reagent"):
        resource = related(test.lab_id, "resource", data.get(key), "active", lock=True)
        stored = resource.data
        if (
            stored["category"] != key
            or parse_datetime(stored["valid_until"]) <= timezone.now()
        ):
            raise ValidationError(f"{resource.title} 类型错误或已过期。")
        if key == "qualification" and (
            stored["user_id"] != analyst
            or stored["method"] != test.data["standard"]["method"]
        ):
            raise ValidationError("分析员未取得该方法资格。")
        items[key] = {
            "id": str(resource.id),
            "version": resource.version,
            "name": resource.title,
            **stored,
        }
    return items


def calculate(test, payload):
    raw = required(payload, "value", 128)
    standard = test.data["standard"]
    if payload.get("unit", standard["unit"]) != standard["unit"]:
        raise ValidationError("结果单位与方法不一致。")
    if raw in {"<LOD", "<LOQ", "未测"}:
        return raw, raw, "pending"
    normal = decimal(raw) * Decimal(standard["factor"]) + Decimal(standard["offset"])
    rounded = normal.quantize(
        Decimal(1).scaleb(-standard["places"]), rounding=ROUND_HALF_UP
    )
    measured = normal if standard["basis"] == "raw" else rounded
    disposition = (
        "pass"
        if Decimal(standard["lower"]) <= measured <= Decimal(standard["upper"])
        else "fail"
    )
    return raw, str(rounded), disposition


def change(
    actor, record, request_id, action, label, before, *, reason="", signed=False
):
    record.version += 1
    record.save()
    rev = revision(record)
    log(
        actor,
        record.lab,
        record.kind,
        record.id,
        record.version,
        record.code,
        action,
        label,
        request_id,
        before=before,
        after=snapshot(record),
        reason=reason,
        signed=signed,
    )
    return rev


def finish_test(actor, test, key, data, reason, req):
    result = None
    if key == "assign":
        user_id = data.get("user_id")
        analyst = (
            get_user_model().objects.filter(pk=user_id, is_active=True).first()
            if type(user_id) is int
            else None
        )
        if not analyst or ANALYST not in effective_roles(analyst, test.lab_id):
            raise ValidationError("请选择本实验室有效分析员。")
        if test.parent.state not in {"received", "retained"}:
            raise Conflict("样品尚未接收。")
        selected = {k: data.get(k) for k in ("qualification", "instrument", "reagent")}
        test.data.update(resources=resources(test, analyst.id, selected))
        test.assigned_to, test.state = analyst, "assigned"
    elif key == "start":
        test.data["resources"] = resources(
            test, actor.id, {k: v["id"] for k, v in test.data["resources"].items()}
        )
        test.state = "running"
    elif key in {"submit_result", "correct_result"}:
        result = calculate(test, data)
        raw, output, disposition = result
        notes = required(data, "notes", 2000)
        test.data.update(
            original=raw,
            result=output,
            disposition=disposition,
            entered_by=actor.id,
            notes=notes,
            adopted=None,
        )
        test.data.pop("reviewed_by", None)
        test.data.pop("approved_by", None)
        if key == "correct_result":
            test.data.update(high_risk=True, audit_reviewed=False)
            batch = related(test.lab_id, "batch", test.data["batch_id"], lock=True)
            if batch.state == "concluded":
                old = snapshot(batch)
                batch.state = "reopened"
                change(
                    actor,
                    batch,
                    req,
                    "reopen",
                    "检验更正后重开批次",
                    old,
                    reason=reason,
                )
                for report in batch.children.select_for_update().filter(
                    kind="report", state__in=["draft", "published"]
                ):
                    old = snapshot(report)
                    report.data["supersession_required"] = True
                    change(
                        actor,
                        report,
                        req,
                        "invalidate_current",
                        "标记报告待撤回",
                        old,
                        reason=reason,
                    )
        if disposition != "pass":
            set_hold(
                test,
                "OOS" if disposition == "fail" else "PENDING",
                "规格超限" if disposition == "fail" else "结果待判定",
            )
        if data.get("oot") is True:
            set_hold(test, "OOT", "检测趋势异常")
        test.state = "submitted"
    elif key == "record_qc":
        passed = data.get("passed")
        if type(passed) is not bool:
            raise ValidationError("请选择质控结论。")
        test.data.update(qc=passed, qc_note=required(data, "notes", 500))
        if not passed:
            set_hold(test, "QC", test.data["qc_note"])
    elif key == "open_hold":
        code = data.get("code")
        if code not in {"OOS", "OOT", "QC", "DEVIATION"}:
            raise ValidationError("调查类型无效。")
        set_hold(test, code, reason)
    elif key == "close_hold":
        pk = data.get("hold_id")
        hold = active_holds(test).filter(pk=pk).first() if type(pk) is int else None
        if not hold:
            raise Conflict("该冻结已关闭或不存在。")
        if hold.code == "QC" and test.data.get("qc") is not True:
            raise Conflict("先记录合格的质控复查结果。")
        hold.closed_at, hold.resolution = timezone.now(), reason
        hold.save(update_fields=["closed_at", "resolution"])
        test.data["last_closed_hold"] = {
            "id": hold.pk,
            "code": hold.code,
            "resolution": reason,
        }
    elif key == "authorize_retest":
        if not active_holds(test).exists():
            raise Conflict("请先登记关联异常。")
        if test.data.get("retest_of"):
            raise Conflict("请从原检验授权复测。")
        clean = {k: test.data[k] for k in ("standard", "batch_id")}
        new(
            actor,
            test.lab,
            "test",
            test.title + "（复测）",
            {**clean, "retest_of": str(test.id), "reason": reason},
            req,
            state="pending",
            parent=test.parent,
        )
    elif key == "adopt_retest":
        retest = related(
            test.lab_id, "test", data.get("retest_id"), "approved", lock=True
        )
        if retest.data.get("retest_of") != str(test.id):
            raise ValidationError("请选择当前检验的已批准复测。")
        test.data.update(
            adopted={
                "id": str(retest.id),
                "version": retest.version,
                "result": retest.data["result"],
                "disposition": retest.data["disposition"],
            },
            high_risk=True,
            audit_reviewed=False,
        )
        test.state = "submitted"
    elif key == "review_audit":
        if actor.id in {test.assigned_to_id, test.data.get("entered_by")}:
            raise PermissionDenied("变更审查须独立执行。")
        test.data["audit_reviewed"] = True
    elif key in {"review_result", "approve_result"}:
        passed = test.data.get("adopted") or test.data
        if (
            active_holds(test).exists()
            or test.data.get("qc") is not True
            or passed.get("disposition") not in {"pass", "fail"}
        ):
            raise Conflict("存在未处置异常、未完成质控或待判定结果。")
        if test.data.get("high_risk") and not test.data.get("audit_reviewed"):
            raise Conflict("请先完成变更审计审查。")
        keyfield = "reviewed_by" if key == "review_result" else "approved_by"
        test.data[keyfield] = actor.id
        test.state = "reviewed" if key == "review_result" else "approved"
    return result
