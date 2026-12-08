from django.db import migrations

TABLES = (
    "auditevent",
    "signature",
    "signaturerule",
    "revision",
    "resultentry",
    "privatefile",
    "receipt",
)
ACTIONS = ("UPDATE", "DELETE")


def protect(apps, schema_editor):
    if schema_editor.connection.vendor != "mysql":
        return
    for table in TABLES:
        for action in ACTIONS:
            name = f"wl_{table}_{action.lower()}"
            schema_editor.execute(f"DROP TRIGGER IF EXISTS `{name}`")
            schema_editor.execute(
                f"CREATE TRIGGER `{name}` BEFORE {action} ON `lab_{table}` FOR EACH ROW "
                "SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'WiseLab append-only record'"
            )


def remove_protection(apps, schema_editor):
    if schema_editor.connection.vendor != "mysql":
        return
    for table in TABLES:
        for action in ACTIONS:
            schema_editor.execute(
                f"DROP TRIGGER IF EXISTS `wl_{table}_{action.lower()}`"
            )


class Migration(migrations.Migration):
    atomic = False
    dependencies = [("lab", "0001_initial")]
    operations = [migrations.RunPython(protect, remove_protection)]
