from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from .decorators import has_admin_access, role_required
from .forms import (
	ProfileForm,
	RememberMeAuthenticationForm,
	StudentRegistrationForm,
	TeacherRegistrationForm,
)
from .models import User


def _dashboard_url(user):
	if has_admin_access(user):
		return reverse("admin_dashboard")
	if user.role == User.Role.STUDENT:
		return reverse("student_dashboard")
	if user.role == User.Role.TEACHER:
		if user.teacher_status == User.TeacherStatus.APPROVED:
			return reverse("teacher_dashboard")
		return reverse("teacher_pending")
	raise PermissionDenied


def register_student(request):
	if request.method == "POST":
		form = StudentRegistrationForm(request.POST)
		if form.is_valid():
			form.save()
			messages.success(request, "Your student account is ready. You can now log in.")
			return redirect("login_ui")
	else:
		form = StudentRegistrationForm()
	return render(request, "register.html", {"form": form})


def register_teacher(request):
	if request.method == "POST":
		form = TeacherRegistrationForm(request.POST)
		if form.is_valid():
			form.save()
			messages.success(request, "Your teacher application was submitted for administrator approval.")
			return redirect("login_ui")
	else:
		form = TeacherRegistrationForm()
	return render(request, "register_teacher.html", {"form": form})


def login_view(request):
	next_url = request.POST.get("next") or request.GET.get("next", "")
	if request.method == "POST":
		form = RememberMeAuthenticationForm(request, data=request.POST)
		if form.is_valid():
			user = form.get_user()
			if user.role == User.Role.ADMIN and not has_admin_access(user):
				form.add_error(None, "This account does not have administrator access.")
			else:
				login(request, user)
				request.session.set_expiry(14 * 24 * 60 * 60 if form.cleaned_data["remember_me"] else 0)
				messages.success(request, "You are now logged in.")
				if next_url and url_has_allowed_host_and_scheme(
					next_url,
					allowed_hosts={request.get_host()},
					require_https=request.is_secure(),
				):
					return redirect(next_url)
				return redirect(_dashboard_url(user))
		messages.error(request, "Please check your username and password.")
	else:
		form = RememberMeAuthenticationForm(request)
	return render(request, "login.html", {"form": form, "next": next_url})


@login_required
@require_POST
def logout_view(request):
	logout(request)
	messages.success(request, "You have been logged out.")
	return redirect("home")


@login_required
def profile(request):
	if request.method == "POST":
		form = ProfileForm(request.POST, request.FILES, instance=request.user)
		if form.is_valid():
			form.save()
			messages.success(request, "Your profile was updated.")
			return redirect("profile")
	else:
		form = ProfileForm(instance=request.user)
	return render(request, "profile.html", {"form": form})


@role_required(User.Role.STUDENT)
def student_dashboard(request):
	return render(request, "dashboard/student.html")


@role_required(User.Role.TEACHER)
def teacher_dashboard(request):
	return render(request, "dashboard/teacher.html")


@role_required(User.Role.ADMIN)
def admin_dashboard(request):
	return render(request, "dashboard/admin.html")


@login_required
def teacher_pending(request):
	if request.user.role != User.Role.TEACHER:
		raise PermissionDenied
	if request.user.teacher_status == User.TeacherStatus.APPROVED:
		return redirect("teacher_dashboard")
	return render(request, "dashboard/teacher_pending.html")
