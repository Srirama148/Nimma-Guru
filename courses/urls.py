from django.urls import path

from . import learning_views, views


app_name = "courses"

urlpatterns = [
	path("", views.course_list, name="list"),
	path("create/", views.course_create, name="create"),
	path("my-courses/", views.teacher_courses, name="teacher_courses"),
	path("<slug:slug>/enroll/", learning_views.course_enroll, name="enroll"),
	path("<slug:slug>/learn/", learning_views.course_learn, name="learn"),
	path("<slug:slug>/learn/<int:lesson_id>/", learning_views.lesson_detail, name="lesson"),
	path("<slug:slug>/progress/", learning_views.course_progress, name="progress"),
	path("<slug:slug>/preview/", learning_views.teacher_preview, name="preview"),
	path("<slug:slug>/preview/<int:lesson_id>/", learning_views.teacher_preview, name="lesson_preview"),
	path("<slug:slug>/edit/", views.course_edit, name="edit"),
	path("<slug:slug>/delete/", views.course_delete, name="delete"),
	path("<slug:slug>/status/", views.course_status, name="status"),
	path("<slug:slug>/", views.course_detail, name="detail"),
]