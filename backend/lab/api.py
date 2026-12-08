from copy import deepcopy
import csv
import uuid

from django.conf import settings
from django.contrib.auth import authenticate, get_user_model, login, logout
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import DatabaseError
from django.http import FileResponse, HttpResponse
from django.middleware.csrf import get_token
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_protect, ensure_csrf_cookie
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from . import actions, knowledge
from .files import sha256, safe_name, storage
from .models import (
    AuditEvent,
    ControlledRecord,
    Delegation,
    Job,
    KnowledgeChunk,
    KnowledgeVersion,
    Laboratory,
    Membership,
    PrivateFile,
    Signature,
    SignatureRule,
    Station,
)
from .policy import (
    ADMIN_ACTIONS,
    ALL,
    READ,
    ROLES,
    effective_roles,
    memberships,
    record_scope,
    require,
)
from .workflow import (
    ACTIONS,
    CREATORS,
    Conflict,
    action_items,
    change,
    date_value,
    digest,
    log,
    required,
    snapshot,
)


def payload(request):
    if not isinstance(request.data, dict):
        raise ValidationError("请求正文必须为对象。")
    return dict(request.data.items())


def lab_for(request, lab_id):
    lab = Laboratory.objects.filter(pk=lab_id).first()
    if not lab or not effective_roles(request.user, lab_id):
        raise NotFound("实验室不存在或不可访问。")
    return lab


def keyed(request, lab, label, data, fn):
    try:
        return actions.once(
            request.user,
            request.headers.get("Idempotency-Key"),
            digest([lab.pk, label, {k: v for k, v in data.items() if k != "password"}]),
            fn,
        )
    except DatabaseError as exc:
        cause = exc.__cause__
        if cause and cause.args and cause.args[0] in {1205, 1213}:
            raise Conflict("记录正在被其他操作处理，请重试。") from exc
        raise


@method_decorator(ensure_csrf_cookie, name="dispatch")
class Session(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth"

    def get(self, request):
        get_token(request)
        user = request.user
        if not user.is_authenticated:
            return Response({"user": None, "demo": settings.DEMO})
        available = []
        for lab in Laboratory.objects.filter(id__in=memberships(user).values("lab_id")):
            roles = effective_roles(user, lab.id)
            if roles:
                available.append(
                    {
                        "id": lab.id,
                        "code": lab.code,
                        "name": lab.name,
                        "roles": sorted(roles),
                        "labels": [ROLES[role] for role in sorted(roles)],
                    }
                )
        return Response(
            {
                "user": {
                    "id": user.id,
                    "name": user.get_full_name() or user.username,
                    "username": user.username,
                },
                "labs": available,
                "demo": settings.DEMO,
            }
        )

    @method_decorator(csrf_protect)
    def post(self, request):
        data = payload(request)
        user = authenticate(
            request,
            username=required(data, "username", 150),
            password=required_password(data),
        )
        if not user or not memberships(user).exists():
            raise PermissionDenied("账号、凭据或实验室授权无效。")
        login(request, user)
        return self.get(request)

    @method_decorator(csrf_protect)
    def delete(self, request):
        logout(request)
        return Response(status=204)


def required_password(data):
    value = data.get("password")
    if not isinstance(value, str) or not 1 <= len(value) <= 256:
        raise ValidationError("密码格式无效。")
    return value


def row(record):
    return {
        "id": str(record.id),
        "code": record.code,
        "title": record.title,
        "kind": record.kind,
        "data": record.data,
        "state": record.state,
        "version": record.version,
        "parent": str(record.parent_id) if record.parent_id else None,
        "parent_code": record.parent.code if record.parent_id else None,
        "assigned_to": record.assigned_to_id,
        "updated_at": record.updated_at.isoformat(),
        "held": getattr(record, "open_holds", None)
        if hasattr(record, "open_holds")
        else (
            record.holds.filter(closed_at__isnull=True).exists()
            if record.kind == "test"
            else False
        ),
    }


def integer_query(data, key, default, upper):
    try:
        value = int(data.get(key, default))
    except (ValueError, TypeError):
        raise ValidationError(f"{key} 无效。")
    return max(1, min(upper, value))


def paginated(qs, query, serializer):
    size = integer_query(query, "limit", 30, 100)
    page = integer_query(query, "page", 1, 1_000_000)
    start = (page - 1) * size
    return Response(
        {
            "items": [serializer(item) for item in qs[start : start + size]],
            "total": qs.count(),
            "page": page,
            "limit": size,
        }
    )


class Records(APIView):
    def get(self, request, lab_id, kind):
        from django.db.models import Exists, OuterRef, Q
        from .models import Hold

        lab = lab_for(request, lab_id)
        if kind not in READ:
            raise NotFound()
        qs = record_scope(
            request.user, lab.id, kind, ControlledRecord.objects.all()
        ).select_related("parent")
        qs = qs.annotate(
            open_holds=Exists(
                Hold.objects.filter(test_id=OuterRef("pk"), closed_at__isnull=True)
            )
        )
        q = request.query_params
        search = q.get("q", "")[:180]
        if search:
            qs = qs.filter(
                Q(title__icontains=search)
                | Q(code__icontains=search)
                | Q(parent__code__icontains=search)
            )
        if q.get("state"):
            qs = qs.filter(state=q["state"])
        elif q.get("states"):
            qs = qs.filter(state__in=q["states"].split(",")[:10])
        if q.get("category"):
            qs = qs.filter(data__category=q["category"])
        if q.get("held") in {"0", "1"}:
            qs = qs.filter(open_holds=q["held"] == "1")
        if q.get("mine") == "1":
            qs = qs.filter(assigned_to=request.user)
        return paginated(qs.order_by("-updated_at", "id"), q, row)

    def post(self, request, lab_id, kind):
        lab = lab_for(request, lab_id)
        if kind not in CREATORS:
            raise NotFound()
        data = payload(request)
        return Response(
            keyed(
                request,
                lab,
                f"create:{kind}",
                data,
                lambda req: actions.create(request.user, lab, kind, data, req),
            ),
            status=201,
        )


class Record(APIView):
    def get(self, request, lab_id, record_id):
        lab = lab_for(request, lab_id)
        record = actions.lookup(request.user, lab, record_id)
        values = row(record)
        values.update(
            actions=action_items(request.user, record),
            holds=list(
                record.holds.order_by("id").values(
                    "id", "code", "reason", "closed_at", "resolution"
                )
            ),
            revisions=list(
                record.revisions.order_by("-version").values(
                    "version", "content", "digest", "created_at"
                )[:30]
            ),
            entries=list(
                record.entries.order_by("-id").values(
                    "original",
                    "calculated",
                    "unit",
                    "disposition",
                    "reason",
                    "created_at",
                    "previous_id",
                )
            ),
            signatures=list(
                Signature.objects.filter(revision__record=record)
                .order_by("id")
                .values(
                    "signer_name",
                    "action",
                    "meaning",
                    "rule_version",
                    "position",
                    "remark",
                    "signed_at",
                    "digest",
                    "revision__version",
                )
            ),
            files=list(
                record.files.order_by("-version").values(
                    "id", "name", "version", "purpose", "digest"
                )
            ),
            jobs=list(
                Job.objects.filter(record=record).values(
                    "version", "kind", "status", "attempts"
                )
            ),
        )
        return Response(values)


class RecordAction(APIView):
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "signature"

    def post(self, request, lab_id, record_id, action):
        lab = lab_for(request, lab_id)
        data = payload(request)

        def perform(req):
            record = actions.lookup(request.user, lab, record_id, lock=True)
            return actions.perform(request.user, record, action, data, req)

        return Response(keyed(request, lab, f"{record_id}:{action}", data, perform))


class Attachment(APIView):
    def post(self, request, lab_id, record_id):
        lab = lab_for(request, lab_id)
        upload = request.FILES.get("file")
        if not upload or upload.size > 20_000_000:
            raise ValidationError("上传文件须小于 20 MB。")
        content = upload.read()
        data = {
            "digest": sha256(content),
            "version": request.data.get("version"),
            "name": safe_name(upload.name),
        }

        def attach(req):
            from django.core.files.base import ContentFile

            obj = actions.lookup(request.user, lab, record_id, lock=True)
            require(request.user, lab.id, {"analyst"})
            if (
                obj.kind != "test"
                or obj.assigned_to_id != request.user.id
                or obj.state != "running"
            ):
                raise PermissionDenied("仅当前分析员可为执行中的检验上传原始记录。")
            if data["version"] != str(obj.version):
                raise Conflict()
            old = deepcopy(snapshot(obj))
            stored = storage().save(f"raw/{obj.id}/{req}", ContentFile(content))
            file = PrivateFile.objects.create(
                record=obj,
                version=obj.version + 1,
                purpose="raw",
                name=data["name"],
                storage_key=stored,
                digest=data["digest"],
            )
            obj.data.setdefault("raw_files", []).append(
                {"id": str(file.id), "name": file.name, "digest": file.digest}
            )
            change(request.user, obj, req, "attach", "关联原始记录", old)
            return {"id": str(file.id), "version": obj.version}

        return Response(
            keyed(request, lab, f"{record_id}:attach", data, attach), status=201
        )


class Download(APIView):
    def get(self, request, lab_id, file_id):
        lab = lab_for(request, lab_id)
        file = PrivateFile.objects.filter(pk=file_id, record__lab=lab).first()
        if not file:
            raise NotFound()
        obj = actions.lookup(request.user, lab, file.record_id)
        historical = file.purpose == "report" and (
            obj.state != "published" or obj.data.get("supersession_required")
        )
        if historical:
            require(request.user, lab.id, {"approver", "reviewer", "manager"})
        name = f"历史-{file.name}" if historical else file.name
        response = open_file(file.storage_key, name)
        if historical:
            response["X-WiseLab-Report-Status"] = "historical"
        return response


def open_file(key, name):
    try:
        response = FileResponse(
            storage().open(key, "rb"),
            as_attachment=True,
            filename=name,
            content_type="application/octet-stream",
        )
    except FileNotFoundError:
        raise NotFound("文件尚未生成或不可用。")
    response["Cache-Control"] = "private, no-store"
    return response


AUDIT_FIELDS = {
    "object_class": "对象类描述",
    "method": "方法描述",
    "object_key": "关键字1",
    "actor_name": "操作用户姓名",
    "operation_type": "操作类型",
    "station_code": "操作工作站编码",
    "station_name": "操作工作站名称",
    "occurred_at": "操作时刻（精确至毫秒）",
    "timezone_name": "时区",
    "signed": "签名标记",
    "page_en": "画面英文名",
    "page_zh": "画面中文名",
    "button_en": "按钮英文名",
    "button_zh": "按钮描述",
    "object_id": "对象ID",
    "object_version": "对象版本",
    "before": "旧值",
    "after": "新值",
    "reason": "原因",
    "request_id": "请求关联号",
}


def audit_row(entry):
    values = {name: getattr(entry, name) for name in AUDIT_FIELDS}
    values["occurred_at"] = timezone.localtime(entry.occurred_at).isoformat(
        timespec="milliseconds"
    )
    values["request_id"] = str(entry.request_id)
    return values


def csv_safe(value):
    import json

    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


class Audit(APIView):
    def get(self, request, lab_id):
        lab = lab_for(request, lab_id)
        q = request.query_params
        roles = effective_roles(request.user, lab.id)
        if not roles.intersection(ADMIN_ACTIONS["audit"]):
            try:
                record_id = uuid.UUID(q.get("object_id", ""))
            except ValueError:
                raise PermissionDenied("只有授权岗位可查询实验室全量审计。")
            actions.lookup(request.user, lab, record_id)
        qs = AuditEvent.objects.filter(lab=lab).order_by("-occurred_at", "-id")
        for name in ("object_id", "object_key", "actor_name", "button_en"):
            if q.get(name):
                action = f"{name}__icontains" if name == "actor_name" else name
                qs = qs.filter(**{action: q[name][:160]})
        for name, operator in (("from", "gte"), ("to", "lte")):
            if q.get(name):
                qs = qs.filter(**{f"occurred_at__{operator}": date_value(q, name)})
        if q.get("signed") in {"0", "1"}:
            qs = qs.filter(signed=q["signed"] == "1")
        if q.get("format_csv") == "1":
            if qs.count() > 10_000:
                raise ValidationError("请缩小查询范围后导出（最多 10,000 条）。")
            response = HttpResponse("\ufeff", content_type="text/csv; charset=utf-8")
            response["Content-Disposition"] = 'attachment; filename="wiselab-audit.csv"'
            writer = csv.writer(response)
            writer.writerow(AUDIT_FIELDS.values())
            writer.writerows(
                [csv_safe(v) for v in audit_row(entry).values()]
                for entry in qs.iterator()
            )
            return response
        return paginated(qs, q, audit_row)


class Users(APIView):
    def get(self, request, lab_id):
        lab = lab_for(request, lab_id)
        roles = effective_roles(request.user, lab.id)
        if not roles.intersection({"manager", "admin"}):
            raise PermissionDenied()
        items = memberships_for(lab)
        if "admin" not in roles:
            items = items.filter(role="analyst")
        return Response(
            {
                "items": [
                    {
                        "id": m.user_id,
                        "membership_id": m.id,
                        "username": m.user.username,
                        "name": m.user.get_full_name(),
                        "role": m.role,
                        "enabled": m.enabled,
                        "valid_until": m.valid_until,
                        "station": m.station.code,
                        "expected": digest(member_state(m)),
                    }
                    for m in items.select_related("user", "station")
                    if m.user.is_active
                ],
                "roles": {r: ROLES[r] for r in sorted(ALL)},
                "stations": list(
                    Station.objects.filter(lab=lab).values("code", "name")
                ),
            }
        )

    def post(self, request, lab_id):
        lab = lab_for(request, lab_id)
        require(request.user, lab.id, {"admin"})
        data = payload(request)
        username = required(data, "username", 150)
        name = required(data, "name", 90)
        role = data.get("role")
        if role not in ALL:
            raise ValidationError("请选择正式岗位。")
        station = Station.objects.filter(lab=lab, code=data.get("station")).first()
        if not station:
            raise ValidationError("请选择实验室已登记的工作站。")
        until = date_value(data, "valid_until") if data.get("valid_until") else None
        if until and until <= timezone.now():
            raise ValidationError("授权截止日期须在未来。")
        enabled = data.get("enabled", True)
        if type(enabled) is not bool:
            raise ValidationError("授权状态无效。")

        def save(req):
            model = get_user_model()
            user = model.objects.filter(username=username).first()
            if user and not Membership.objects.filter(user=user, lab=lab).exists():
                raise ValidationError("该账号已有独立管理范围。")
            if not user:
                password = required_password(data)
                try:
                    validate_password(password)
                except DjangoValidationError as exc:
                    raise ValidationError({"password": exc.messages}) from exc
                user = model.objects.create_user(
                    username=username, first_name=name, password=password
                )
            if user.id == request.user.id:
                raise PermissionDenied("请由另一位管理员维护当前账号的授权。")
            member, created = Membership.objects.get_or_create(
                user=user, role=role, lab=lab, defaults={"station": station}
            )
            expected = data.get("expected")
            before = {} if created else member_state(member)
            if not created and expected != digest(before):
                raise Conflict()
            member.station, member.enabled, member.valid_until = station, enabled, until
            member.save()
            log(
                request.user,
                lab,
                "membership",
                member.pk,
                1,
                username,
                "grant",
                "维护实验室授权",
                req,
                before=before,
                after=member_state(member),
                operation="权限变更",
            )
            return {"id": member.id}

        return Response(keyed(request, lab, "users", data, save))


def member_state(member):
    return {
        "station": member.station.code,
        "enabled": member.enabled,
        "role": member.role,
        "valid_until": member.valid_until.isoformat() if member.valid_until else None,
    }


def memberships_for(lab):
    return Membership.objects.filter(lab=lab).order_by("user__username", "role")


class Delegations(APIView):
    def get(self, request, lab_id):
        lab = lab_for(request, lab_id)
        require(request.user, lab.id, {"approver", "admin"})
        return Response(
            list(
                Delegation.objects.filter(lab=lab).values(
                    "id",
                    "principal__username",
                    "delegate__username",
                    "role",
                    "starts",
                    "ends",
                    "revoked",
                )
            )
        )

    def post(self, request, lab_id):
        lab = lab_for(request, lab_id)
        require(request.user, lab.id, {"approver"})
        data = payload(request)

        def save(req):
            if type(data.get("revoke")) is int:
                grant = (
                    Delegation.objects.select_for_update()
                    .filter(pk=data["revoke"], lab=lab, revoked=False)
                    .first()
                )
                if not grant:
                    raise Conflict()
                grant.revoked = True
                grant.save(update_fields=["revoked"])
                log(
                    request.user,
                    lab,
                    "membership",
                    grant.pk,
                    2,
                    str(grant.pk),
                    "revoke_delegate",
                    "撤销代理授权",
                    req,
                )
                return {"id": grant.pk}
            role = data.get("role")
            if role not in {"reviewer", "approver"}:
                raise ValidationError("请选择复核或批准代理。")
            start, end = date_value(data, "starts"), date_value(data, "ends")
            if end <= start or end <= timezone.now():
                raise ValidationError("代理有效期无效。")
            model = get_user_model()
            users = [
                model.objects.filter(
                    username=required(data, key, 150), is_active=True
                ).first()
                for key in ("principal", "delegate")
            ]
            principal, delegate = users
            if not all(users) or len({principal.pk, delegate.pk, request.user.pk}) != 3:
                raise ValidationError("申请人、代理人和批准人须为不同实验室成员。")
            if (
                not memberships(principal).filter(lab=lab, role=role).exists()
                or not memberships(delegate).filter(lab=lab).exists()
            ):
                raise ValidationError("代理须基于有效岗位和实验室授权。")
            grant = Delegation.objects.create(
                lab=lab,
                role=role,
                principal=principal,
                delegate=delegate,
                approved_by=request.user,
                starts=start,
                ends=end,
            )
            log(
                request.user,
                lab,
                "membership",
                grant.pk,
                1,
                str(grant.pk),
                "grant_delegate",
                "批准代理授权",
                req,
                after={
                    "principal": principal.pk,
                    "delegate": delegate.pk,
                    "ends": end.isoformat(),
                    "role": role,
                },
            )
            return {"id": grant.pk}

        return Response(keyed(request, lab, "delegations", data, save))


class Rules(APIView):
    def get(self, request, lab_id):
        lab = lab_for(request, lab_id)
        require(request.user, lab.id, ADMIN_ACTIONS["rule_manage"])
        labels = {
            action: spec.label
            for items in ACTIONS.values()
            for action, spec in items.items()
            if spec.sign
        }
        latest = {}
        for rule in SignatureRule.objects.filter(lab=lab).order_by(
            "action", "-version"
        ):
            if rule.action not in latest:
                latest[rule.action] = {
                    "action": rule.action,
                    "label": labels.get(rule.action, rule.action),
                    "version": rule.version,
                    "meaning": rule.meaning,
                    "roles": rule.roles,
                    "remark_required": rule.remark_required,
                    "enabled": rule.enabled,
                }
        return Response(list(latest.values()))

    def post(self, request, lab_id):
        lab = lab_for(request, lab_id)
        require(request.user, lab.id, ADMIN_ACTIONS["rule_manage"])
        data = payload(request)
        action = required(data, "action", 60)
        choices = {
            a: s for entries in ACTIONS.values() for a, s in entries.items() if s.sign
        }
        spec = choices.get(action)
        roles = data.get("roles")
        if (
            not spec
            or not isinstance(roles, list)
            or not 1 <= len(roles) <= 4
            or not all(r in spec.roles for r in roles)
        ):
            raise ValidationError("该动作仅允许同岗位顺序签署，签署人数须为 1–4。")
        if (
            type(data.get("enabled")) is not bool
            or type(data.get("remark_required")) is not bool
        ):
            raise ValidationError("配置状态无效。")

        def save(req):
            Laboratory.objects.select_for_update().get(pk=lab.pk)
            previous = (
                SignatureRule.objects.filter(lab=lab, action=action)
                .order_by("-version")
                .first()
            )
            version = previous.version if previous else 0
            if data.get("version") != version:
                raise Conflict()
            attrs = {
                "meaning": required(data, "meaning", 160),
                "roles": roles,
                "remark_required": data["remark_required"],
                "enabled": data["enabled"],
            }
            rule = SignatureRule.objects.create(
                lab=lab, action=action, version=version + 1, **attrs
            )
            log(
                request.user,
                lab,
                "signature",
                rule.pk,
                rule.version,
                action,
                "configure",
                "更新签名配置",
                req,
                before={k: getattr(previous, k) for k in attrs} if previous else {},
                after=attrs,
            )
            return {"id": rule.id, "version": rule.version}

        return Response(keyed(request, lab, "rules", data, save))


class KnowledgeLibrary(APIView):
    def get(self, request, lab_id):
        lab = lab_for(request, lab_id)
        roles = effective_roles(request.user, lab.id)
        if roles.intersection({"admin", "it", "approver"}):
            qs = KnowledgeVersion.objects.filter(document__lab=lab)
        else:
            qs = knowledge.visible_versions(request.user, lab)
        return paginated(
            qs.select_related("document").order_by("document__title", "-version"),
            request.query_params,
            lambda v: {
                "id": v.id,
                "title": v.document.title,
                "category": v.document.category,
                "name": v.name,
                "version": v.version,
                "roles": v.roles,
                "state": v.state,
                "indexed": v.indexed,
            },
        )

    def post(self, request, lab_id):
        lab = lab_for(request, lab_id)
        upload = request.FILES.get("file")
        if not upload or upload.size > knowledge.MAX_FILE:
            raise ValidationError("请选择不超过 12 MB 的文档。")
        data = {
            "title": request.data.get("title"),
            "category": request.data.get("category"),
            "roles": request.data.getlist("roles"),
            "digest": sha256(upload.read()),
            "name": safe_name(upload.name),
        }
        upload.seek(0)
        return Response(
            keyed(
                request,
                lab,
                "knowledge:upload",
                data,
                lambda req: knowledge.upload(request.user, lab, data, upload, req),
            ),
            status=201,
        )


class KnowledgeAction(APIView):
    def post(self, request, lab_id, version_id, action):
        lab = lab_for(request, lab_id)
        data = payload(request)
        return Response(
            keyed(
                request,
                lab,
                f"knowledge:{version_id}:{action}",
                data,
                lambda req: knowledge.set_state(
                    request.user, lab, version_id, action, req, data.get("version")
                ),
            )
        )


class KnowledgeQuestion(APIView):
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "knowledge"

    def post(self, request, lab_id):
        lab = lab_for(request, lab_id)
        answer = knowledge.ask(
            request.user, lab, required(payload(request), "question", 1000)
        )
        return Response(answer)


class KnowledgeCitation(APIView):
    def get(self, request, lab_id, chunk_id):
        lab = lab_for(request, lab_id)
        chunk = (
            KnowledgeChunk.objects.filter(
                pk=chunk_id, version__in=knowledge.visible_versions(request.user, lab)
            )
            .select_related("version__document")
            .first()
        )
        if not chunk:
            raise NotFound()
        data = knowledge.cite(chunk)
        data["text"] = chunk.text
        data["source_id"] = chunk.version_id
        return Response(data)


class KnowledgeFile(APIView):
    def get(self, request, lab_id, version_id):
        lab = lab_for(request, lab_id)
        version = (
            knowledge.visible_versions(request.user, lab).filter(pk=version_id).first()
        )
        if not version:
            raise NotFound()
        return open_file(version.storage_key, version.name)


class Operations(APIView):
    def get(self, request, lab_id):
        lab = lab_for(request, lab_id)
        require(request.user, lab.id, ADMIN_ACTIONS["operate"])
        return paginated(
            Job.objects.filter(record__lab=lab)
            .select_related("record")
            .order_by("-id"),
            request.query_params,
            lambda job: {
                "id": job.id,
                "code": job.record.code,
                "kind": job.kind,
                "version": job.version,
                "status": job.status,
                "attempts": job.attempts,
            },
        )

    def post(self, request, lab_id):
        lab = lab_for(request, lab_id)
        require(request.user, lab.id, ADMIN_ACTIONS["operate"])
        data = payload(request)

        def retry(req):
            job = (
                Job.objects.select_for_update()
                .filter(record__lab=lab, id=data.get("id"), status="failed")
                .first()
            )
            if not job:
                raise Conflict("仅失败任务可重试。")
            job.status, job.attempts, job.schedule = "pending", 0, timezone.now()
            job.save()
            log(
                request.user,
                lab,
                job.record.kind,
                job.record.id,
                job.version,
                job.record.code,
                "retry_job",
                "重试任务",
                req,
            )
            return {"id": job.id}

        return Response(keyed(request, lab, "job:retry", data, retry))
