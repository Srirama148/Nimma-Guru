from django.urls import path

from . import views

urlpatterns = [
	path("student/", views.student_dashboard, name="student_dashboard"),
	path("student/analytics/", views.student_analytics, name="student_analytics"),
	path("student/analytics/export/", views.student_analytics_export, name="student_analytics_export"),
	path("teacher/", views.teacher_dashboard, name="teacher_dashboard"),
	path("teacher/analytics/", views.teacher_analytics, name="teacher_analytics"),
	path("teacher/analytics/export/", views.teacher_analytics_export, name="teacher_analytics_export"),
	path("admin/", views.admin_dashboard, name="admin_dashboard"),
	path("admin/analytics/", views.admin_analytics, name="admin_analytics"),
	path("admin/analytics/export/", views.admin_analytics_export, name="admin_analytics_export"),
	path("admin/teachers/<int:user_id>/review/", views.review_teacher, name="review_teacher"),
]