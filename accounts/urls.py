from django.contrib.auth import views as auth_views
from django.urls import path, reverse_lazy

from . import views

urlpatterns = [
	path("login/", views.login_view, name="login_ui"),
	path("register/", views.register_student, name="register_ui"),
	path("register/teacher/", views.register_teacher, name="register_teacher"),
	path("logout/", views.logout_view, name="logout"),
	path("profile/", views.profile, name="profile"),
	path("dashboard/teacher/pending/", views.teacher_pending, name="teacher_pending"),
	path(
		"forgot-password/",
		auth_views.PasswordResetView.as_view(
			template_name="password_reset_form.html",
			email_template_name="registration/password_reset_email.html",
			subject_template_name="registration/password_reset_subject.txt",
			success_url=reverse_lazy("password_reset_done"),
		),
		name="password_reset",
	),
	path(
		"password-reset/done/",
		auth_views.PasswordResetDoneView.as_view(
			template_name="password_reset_done.html",
		),
		name="password_reset_done",
	),
	path(
		"reset/<uidb64>/<token>/",
		auth_views.PasswordResetConfirmView.as_view(
			template_name="password_reset_confirm.html",
			success_url=reverse_lazy("password_reset_complete"),
		),
		name="password_reset_confirm",
	),
	path(
		"reset/done/",
		auth_views.PasswordResetCompleteView.as_view(
			template_name="password_reset_complete.html",
		),
		name="password_reset_complete",
	),
]