import hashlib
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape

from django.core.files.storage import FileSystemStorage
from django.conf import settings
from django.utils import timezone
from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from .models import PrivateFile, Signature


def storage():
    return FileSystemStorage(location=settings.MEDIA_ROOT)


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def make_report(record, version):
    buffer = BytesIO()
    rev = record.revisions.get(version=version)
    data = rev.content["data"]
    pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    body = ParagraphStyle(
        "body", fontName="STSong-Light", fontSize=10, leading=16, wordWrap="CJK"
    )
    title = ParagraphStyle("title", parent=body, fontSize=19, leading=28)

    def paragraph(value):
        return Paragraph(escape(str(value)), body)

    template = data["result_snapshot"][0]
    report_title = template.get("report_title") or "WiseLab-LIMS 检验报告（COA）"
    story = [
        Paragraph(escape(report_title), title),
        Spacer(1, 12),
        paragraph(f"{record.code}  |  报告版本 {data['edition']}"),
        paragraph(f"批号 {data['lot']}  |  物料 {data['material']}"),
        paragraph("检验结论 " + ("合格" if data["conclusion"] == "pass" else "不合格")),
        Spacer(1, 12),
    ]
    rows = [[paragraph(x) for x in ("样品 / 项目", "结果", "方法 / 标准版本", "判定")]]
    for result in data["result_snapshot"]:
        rows.append(
            [
                paragraph(f"{result['sample']} / {result['item']}"),
                paragraph(f"{result['value']} {result['unit']}"),
                paragraph(
                    f"{result['method']} / {result['standard']} v{result['standard_version']}"
                ),
                paragraph("合格" if result["disposition"] == "pass" else "不合格"),
            ]
        )
    table = Table(rows, colWidths=[126, 68, 168, 42], repeatRows=1)
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e8f1ed")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LINEBELOW", (0, 0), (-1, -1), 0.4, colors.HexColor("#d0ddd7")),
            ]
        )
    )
    story.extend([table, Spacer(1, 14), paragraph(f"模板 {template['template']}")])
    if template.get("report_note"):
        story.append(paragraph(template["report_note"]))
    story.append(paragraph("电子签名"))
    from django.db.models import Q

    steps = Q(
        revision__record=record, revision__version=version - 1, action="publish_report"
    )
    if data.get("batch_revision"):
        steps |= Q(
            revision__record_id=record.parent_id,
            revision__version=data["batch_revision"] - 1,
            action="conclude",
        )
    for row in data["result_snapshot"]:
        steps |= Q(
            revision__record_id=row["id"],
            revision__version=row["version"] - 1,
            action="approve_result",
        )
        steps |= Q(
            revision__record_id=row["id"],
            revision__version=row["version"] - 2,
            action="review_result",
        )
    signing = Signature.objects.filter(steps).order_by("signed_at", "position")
    for sig in signing:
        when = timezone.localtime(sig.signed_at).isoformat(timespec="seconds")
        story.append(
            paragraph(
                f"{sig.signer_name}  |  {sig.meaning}  |  {when}  |  文档版本 {data['edition']}"
            )
        )
    story.append(paragraph(f"记录版本 {version}  |  内容摘要 {rev.digest}"))
    SimpleDocTemplate(buffer, title=f"WiseLab-LIMS {record.code}").build(story)
    return buffer.getvalue()


def store_report(record, version):
    from django.core.files.base import ContentFile

    existing = PrivateFile.objects.filter(
        record=record, version=version, purpose="report"
    ).first()
    if existing:
        return
    data = make_report(record, version)
    name = f"{record.code}-v{version}.pdf"
    stored = storage().save(f"reports/{record.id}/{name}", ContentFile(data))
    PrivateFile.objects.create(
        record=record,
        version=version,
        purpose="report",
        name=name,
        storage_key=stored,
        digest=sha256(data),
    )


def safe_name(value):
    return Path(value.replace("\\", "/")).name[:180] or "attachment"
