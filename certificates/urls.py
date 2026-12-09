from django.urls import path

from . import views


app_name = "certificates"

urlpatterns = [
    path("", views.student_certificates, name="student_list"),
    path("teacher/", views.teacher_certificates, name="teacher_manage"),
    path("manage/", views.admin_certificates, name="admin_manage"),
    path("manage/<str:certificate_id>/revoke/", views.revoke_certificate, name="revoke"),
    path("<str:certificate_id>/", views.certificate_detail, name="detail"),
    path("<str:certificate_id>/pdf/", views.certificate_pdf, name="pdf"),
    path("verify/<str:certificate_id>/", views.verify_certificate, name="verify"),
]
