from html import escape
import base64
import uuid

from django.http import HttpResponse
from reportlab.graphics.barcode import createBarcodeDrawing
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from . import actions
from .api import integer_query, keyed, lab_for, payload


class Label(APIView):
    def get(self, request, lab_id, record_id):
        lab = lab_for(request, lab_id)
        sample = actions.lookup(request.user, lab, record_id)
        if sample.kind != "sample":
            raise NotFound()
        number = integer_query(request.query_params, "copies", 1, 10)
        if number > 1 and sample.data.get("label_copies") != number:
            raise ValidationError("请使用已登记的标签份数。")
        image = createBarcodeDrawing(
            "Code128", value=sample.code, barWidth=0.7, barHeight=28
        ).asString("svg")
        img = base64.b64encode(image.encode("utf-8")).decode("ascii")
        cards = "".join(
            f"<article><strong>{escape(sample.title)}</strong>"
            f'<img alt="样品条码" src="data:image/svg+xml;base64,{img}">'
            f"<div>{escape(sample.code)}</div></article>"
            for _ in range(number)
        )
        response = HttpResponse(
            '<!doctype html><html lang="zh-CN"><meta charset="UTF-8">'
            "<title>WiseLab 样品标签</title><style>body{font:14px sans-serif}"
            "article{width:max-content;padding:9px;margin:8px;border:1px solid #ccc;break-inside:avoid}"
            "img{display:block;margin:4px 0}</style>" + cards + "</html>"
        )
        response["Cache-Control"] = "private, no-store"
        return response


class BulkResults(APIView):
    def post(self, request, lab_id):
        lab = lab_for(request, lab_id)
        data = payload(request)
        rows = data.get("results")
        if (
            not isinstance(rows, list)
            or not 1 <= len(rows) <= 25
            or not all(isinstance(row, dict) for row in rows)
        ):
            raise ValidationError("每次提交 1–25 行检验结果。")
        try:
            identifiers = [uuid.UUID(row.get("id", "")) for row in rows]
        except (ValueError, TypeError, AttributeError):
            raise ValidationError("检验记录编号无效。")
        if len(set(identifiers)) != len(identifiers):
            raise ValidationError("不得重复提交同一检验。")

        def save(req):
            return {
                "items": [
                    actions.perform(
                        request.user,
                        actions.lookup(request.user, lab, identifier, lock=True),
                        "submit_result",
                        row,
                        req,
                    )
                    for identifier, row in sorted(
                        zip(identifiers, rows), key=lambda pair: pair[0]
                    )
                ]
            }

        return Response(keyed(request, lab, "bulk:result", data, save))
