from django.http import JsonResponse
from django.urls import path

from lab import api, webextras

scope = "api/v1/labs/<int:lab_id>/"
urlpatterns = [
    path("api/v1/health/", lambda request: JsonResponse({"status": "ok"})),
    path("api/v1/session/", api.Session.as_view()),
    path(scope + "records/<str:kind>/", api.Records.as_view()),
    path(scope + "record/<uuid:record_id>/", api.Record.as_view()),
    path(
        scope + "record/<uuid:record_id>/actions/<slug:action>/",
        api.RecordAction.as_view(),
    ),
    path(scope + "record/<uuid:record_id>/attachments/", api.Attachment.as_view()),
    path(scope + "files/<uuid:file_id>/", api.Download.as_view()),
    path(scope + "audit/", api.Audit.as_view()),
    path(scope + "record/<uuid:record_id>/label/", webextras.Label.as_view()),
    path(scope + "bulk-results/", webextras.BulkResults.as_view()),
    path(scope + "users/", api.Users.as_view()),
    path(scope + "delegations/", api.Delegations.as_view()),
    path(scope + "signature-rules/", api.Rules.as_view()),
    path(scope + "operations/", api.Operations.as_view()),
    path(scope + "knowledge/", api.KnowledgeLibrary.as_view()),
    path(
        scope + "knowledge/versions/<int:version_id>/<slug:action>/",
        api.KnowledgeAction.as_view(),
    ),
    path(scope + "knowledge/ask/", api.KnowledgeQuestion.as_view()),
    path(
        scope + "knowledge/citations/<int:chunk_id>/", api.KnowledgeCitation.as_view()
    ),
    path(scope + "knowledge/files/<int:version_id>/", api.KnowledgeFile.as_view()),
]
