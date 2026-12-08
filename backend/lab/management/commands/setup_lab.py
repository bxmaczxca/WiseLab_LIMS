import os

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.core.exceptions import ValidationError
from django.contrib.auth.password_validation import validate_password
from django.db import transaction

from lab.models import Laboratory, Membership, SignatureRule, Station
from lab.policy import ADMIN, ALL, DEMO, ROLES
from lab.workflow import ACTIONS


class Command(BaseCommand):
    help = "Initialize lab, workstation, roles and required signing rules."

    def add_arguments(self, parser):
        parser.add_argument("--demo", action="store_true")

    @transaction.atomic
    def handle(self, *args, **options):
        demo = options["demo"]
        if demo and not settings.DEMO:
            raise CommandError("Demo accounts require WISELAB_MODE=demo.")
        username = os.getenv("WISELAB_ADMIN_USER", "wiselab-admin")
        password = os.getenv(
            "WISELAB_DEMO_PASSWORD" if demo else "WISELAB_ADMIN_PASSWORD"
        )
        if not password:
            raise CommandError("Supply the applicable bootstrap password.")
        try:
            validate_password(password)
        except ValidationError as exc:
            raise CommandError(
                "Choose a bootstrap password meeting the password policy."
            ) from exc
        lab, _ = Laboratory.objects.get_or_create(
            code="DEMO-QC" if demo else "QC",
            defaults={
                "name": "制药 QC 演示实验室"
                if demo
                else os.getenv("WISELAB_LAB_NAME", "质量控制实验室"),
                "site": "演示站点"
                if demo
                else os.getenv("WISELAB_SITE_NAME", "主站点"),
            },
        )
        station, _ = Station.objects.get_or_create(
            code=lab.code + "-01", defaults={"lab": lab, "name": "实验室工作站"}
        )
        role_map = {f"demo-{r}": r for r in sorted(ALL)} if demo else {username: ADMIN}
        if demo:
            role_map["demo-custodian2"] = "custodian"
        for login, role in role_map.items():
            user, created = get_user_model().objects.get_or_create(
                username=login, defaults={"first_name": ROLES[role]}
            )
            if created:
                user.set_password(password)
                user.save(update_fields=["password"])
            elif not Membership.objects.filter(user=user, lab=lab).exists():
                raise CommandError(
                    f"Existing account {login} belongs to a different authorization scope."
                )
            Membership.objects.get_or_create(
                user=user, lab=lab, role=role, defaults={"station": station}
            )
            if demo:
                Membership.objects.get_or_create(
                    user=user, lab=lab, role=DEMO, defaults={"station": station}
                )
        for group in ACTIONS.values():
            for action, spec in group.items():
                if spec.sign:
                    SignatureRule.objects.get_or_create(
                        lab=lab,
                        action=action,
                        version=1,
                        defaults={
                            "meaning": spec.label,
                            "roles": list(spec.roles[:1]),
                            "remark_required": spec.reason,
                        },
                    )
        self.stdout.write(self.style.SUCCESS(f"Initialized {lab.code}."))
