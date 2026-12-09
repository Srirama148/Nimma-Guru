import csv
import io

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from accounts.decorators import role_required
from accounts.models import User
from accounts.services import update_teacher_approval
from courses.models import Course
from certificates.models import Certificate
from certificates.services import ensure_eligible_certificates

from .services import (
	get_admin_analytics_data,
	get_admin_dashboard_data,
	get_student_analytics_data,
	get_student_dashboard_data,
	get_teacher_analytics_data,
	get_teacher_dashboard_data,
)


PLATFORM_FEATURES = [
	{"icon": "bi-play-btn", "title": "Online Courses", "description": "Follow structured learning paths at a pace that works for you."},
	{"icon": "bi-file-earmark-pdf", "title": "PDF Study Materials", "description": "Find subject-focused notes and reference material in one place."},
	{"icon": "bi-chat-square-dots", "title": "AI Chat Assistant", "description": "Get guided explanations for the questions you are exploring."},
	{"icon": "bi-journal-text", "title": "AI Notes Generation", "description": "Turn dense topics into concise, review-friendly notes."},
	{"icon": "bi-lightning-charge", "title": "AI Quiz Generation", "description": "Create quick practice questions to check your understanding."},
	{"icon": "bi-patch-question", "title": "Question Paper Answering", "description": "Work through question papers with step-by-step academic guidance."},
	{"icon": "bi-pencil-square", "title": "Online Examinations", "description": "Practice exam-style questions and build confidence over time."},
	{"icon": "bi-graph-up-arrow", "title": "Performance Tracking", "description": "See your learning progress and identify what to focus on next."},
]

def home(request):
	return render(request, "home.html", {
		"features": PLATFORM_FEATURES,
		"courses": Course.objects.filter(
			status=Course.Status.PUBLISHED,
		).select_related("category", "subject", "teacher").order_by("-created_at", "-pk")[:3],
	})


def _render_page(request, template_name, page_title):
	return render(request, template_name, {"page_title": page_title})


def about(request):
	return _render_page(request, "about.html", "About Us")


def materials(request):
	return _render_page(request, "materials.html", "Study Materials")


def ai_assistant(request):
	return redirect("ai_assistant:chat")


def contact(request):
	return _render_page(request, "contact.html", "Contact Us")


@role_required(User.Role.STUDENT)
def student_dashboard(request):
	ensure_eligible_certificates(request.user)
	context = get_student_dashboard_data(request.user)
	context["certificates"] = Certificate.objects.filter(student=request.user).order_by("-issue_date", "-pk")[:5]
	context.update(dashboard_role="student", dashboard_title="Student Dashboard")
	return render(request, "dashboard/student_dashboard.html", context)


@role_required(User.Role.TEACHER)
def teacher_dashboard(request):
	context = get_teacher_dashboard_data(request.user)
	context.update(dashboard_role="teacher", dashboard_title="Teacher Dashboard")
	return render(request, "dashboard/teacher_dashboard.html", context)


@role_required(User.Role.ADMIN)
def admin_dashboard(request):
	context = get_admin_dashboard_data(
		request.GET.get("page"),
		request.GET.get("enrollment_page"),
		request.GET.get("status", ""),
		request.GET.get("course", ""),
	)
	context.update(
		dashboard_role="admin",
		dashboard_title="Admin Dashboard",
		can_approve_teachers=request.user.has_perm("accounts.change_user"),
	)
	return render(request, "dashboard/admin_dashboard.html", context)


def _student_analytics_export(user):
	data = get_student_analytics_data(user)
	buffer = io.StringIO()
	writer = csv.writer(buffer)
	writer.writerow(["Category", "Value"])
	for stat in data["stats"]:
		writer.writerow([stat["label"], stat["value"]])
	response = HttpResponse(buffer.getvalue(), content_type="text/csv")
	response["Content-Disposition"] = 'attachment; filename="student_analytics_report.csv"'
	return response


def _teacher_analytics_export(user):
	data = get_teacher_analytics_data(user)
	buffer = io.StringIO()
	writer = csv.writer(buffer)
	writer.writerow(["Metric", "Value"])
	for stat in data["stats"]:
		writer.writerow([stat["label"], stat["value"]])
	response = HttpResponse(buffer.getvalue(), content_type="text/csv")
	response["Content-Disposition"] = 'attachment; filename="teacher_analytics_report.csv"'
	return response


def _admin_analytics_export():
	data = get_admin_analytics_data()
	buffer = io.StringIO()
	writer = csv.writer(buffer)
	writer.writerow(["Metric", "Value"])
	for stat in data["stats"]:
		writer.writerow([stat["label"], stat["value"]])
	response = HttpResponse(buffer.getvalue(), content_type="text/csv")
	response["Content-Disposition"] = 'attachment; filename="admin_analytics_report.csv"'
	return response


@role_required(User.Role.STUDENT)
def student_analytics(request):
	data = get_student_analytics_data(request.user)
	data.update(dashboard_role="student", dashboard_title="Student Performance Analytics")
	return render(request, "dashboard/performance_analytics.html", data)


@role_required(User.Role.STUDENT)
def student_analytics_export(request):
	return _student_analytics_export(request.user)


@role_required(User.Role.TEACHER)
def teacher_analytics(request):
	data = get_teacher_analytics_data(request.user)
	data.update(dashboard_role="teacher", dashboard_title="Teacher Performance Analytics")
	return render(request, "dashboard/performance_analytics.html", data)


@role_required(User.Role.TEACHER)
def teacher_analytics_export(request):
	return _teacher_analytics_export(request.user)


@role_required(User.Role.ADMIN)
def admin_analytics(request):
	data = get_admin_analytics_data()
	data.update(dashboard_role="admin", dashboard_title="Admin Performance Analytics")
	return render(request, "dashboard/performance_analytics.html", data)


@role_required(User.Role.ADMIN)
def admin_analytics_export(request):
	return _admin_analytics_export()


@role_required(User.Role.ADMIN)
@require_POST
def review_teacher(request, user_id):
	if not request.user.has_perm("accounts.change_user"):
		raise PermissionDenied

	teacher = get_object_or_404(
		User,
		pk=user_id,
		role=User.Role.TEACHER,
		teacher_status=User.TeacherStatus.PENDING,
	)
	decision = request.POST.get("decision")
	status_by_decision = {
		"approve": User.TeacherStatus.APPROVED,
		"reject": User.TeacherStatus.REJECTED,
	}
	status = status_by_decision.get(decision)
	if not status:
		messages.error(request, "Choose approve or reject for this teacher application.")
		return redirect("admin_dashboard")

	update_teacher_approval(User.objects.filter(pk=teacher.pk), status)
	message = "Teacher application approved." if decision == "approve" else "Teacher application rejected."
	messages.success(request, message)
	return redirect("admin_dashboard")


def page_not_found(request, exception):
	return render(request, "404.html", status=404)
