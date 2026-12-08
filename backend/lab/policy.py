from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied

REQUESTER = "requester"
CUSTODIAN = "custodian"
ANALYST = "analyst"
MANAGER = "manager"
REVIEWER = "reviewer"
APPROVER = "approver"
ADMIN = "admin"
IT = "it"
DEMO = "demo"

ROLES = {
    REQUESTER: "送检与采样",
    CUSTODIAN: "样品管理员",
    ANALYST: "分析员",
    MANAGER: "实验室负责人",
    REVIEWER: "技术复核",
    APPROVER: "质量批准",
    ADMIN: "系统与配置",
    IT: "接口与运行",
    DEMO: "全功能演示",
}
ALL = set(ROLES) - {DEMO}
READ = {
    "order": ALL,
    "batch": ALL,
    "sample": ALL,
    "test": ALL - {REQUESTER},
    "report": ALL,
    "sampling": ALL,
    "standard": ALL,
    "resource": ALL,
}
ADMIN_ACTIONS = {
    "manage_users": {ADMIN},
    "audit": {REVIEWER, APPROVER, ADMIN, IT},
    "knowledge_manage": {ADMIN, IT},
    "knowledge_approve": {APPROVER},
    "rule_manage": {ADMIN},
    "operate": {IT, ADMIN},
}


def memberships(user):
    from .models import Membership

    now = timezone.now()
    return Membership.objects.filter(
        user=user, enabled=True, valid_from__lte=now
    ).filter(Q(valid_until__isnull=True) | Q(valid_until__gt=now))


def effective_roles(user, lab_id):
    from django.conf import settings
    from .models import Delegation

    direct = set(memberships(user).filter(lab_id=lab_id).values_list("role", flat=True))
    if not settings.DEMO:
        direct.discard(DEMO)
    now = timezone.now()
    for grant in Delegation.objects.filter(
        lab_id=lab_id,
        delegate=user,
        starts__lte=now,
        ends__gt=now,
        revoked=False,
        principal__is_active=True,
    ):
        if (
            direct.intersection(ALL)
            and memberships(grant.principal)
            .filter(lab_id=lab_id, role=grant.role)
            .exists()
        ):
            direct.add(grant.role)
    return direct


def require(user, lab_id, roles):
    if not effective_roles(user, lab_id).intersection(roles):
        raise PermissionDenied("当前岗位无权执行此操作。")


def record_scope(user, lab_id, kind, qs):
    roles = effective_roles(user, lab_id)
    if not roles.intersection(READ.get(kind, set())):
        return qs.none()
    qs = qs.filter(lab_id=lab_id, kind=kind)
    if roles <= {REQUESTER, DEMO}:
        return qs.filter(Q(created_by=user) | Q(parent__created_by=user))
    if kind == "test" and roles <= {ANALYST, DEMO}:
        return qs.filter(assigned_to=user)
    return qs


def station_for(user, lab_id):
    membership = (
        memberships(user).filter(lab_id=lab_id).select_related("station").first()
    )
    if not membership:
        raise PermissionDenied("实验室授权已失效。")
    return membership.station
