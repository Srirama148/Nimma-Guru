from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models.deletion import ProtectedError
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from accounts.decorators import has_admin_access, role_required
from accounts.models import User

from .forms import CourseForm
from .models import Course, CourseCategory, Enrollment, Subject


def course_list(request):
	courses = Course.objects.filter(status=Course.Status.PUBLISHED).select_related(
		"category", "subject", "teacher",
	)
	search = request.GET.get("q", "").strip()
	if search:
		courses = courses.filter(
			Q(title__icontains=search)
			| Q(description__icontains=search)
			| Q(subject__name__icontains=search)
			| Q(category__name__icontains=search)
		)

	selected_category = request.GET.get("category", "")
	selected_subject = request.GET.get("subject", "")
	selected_semester = request.GET.get("semester", "")
	selected_difficulty = request.GET.get("difficulty", "")
	if selected_category.isdigit():
		courses = courses.filter(category_id=selected_category)
	if selected_subject.isdigit():
		courses = courses.filter(subject_id=selected_subject)
	if selected_semester.isdigit() and 1 <= int(selected_semester) <= 8:
		courses = courses.filter(subject__semester=selected_semester)
	if selected_difficulty in Course.DifficultyLevel.values:
		courses = courses.filter(difficulty_level=selected_difficulty)

	page = Paginator(courses, 12).get_page(request.GET.get("page"))
	return render(request, "courses/course_list.html", {
		"page_title": "Courses",
		"courses": page,
		"categories": CourseCategory.objects.order_by("name"),
		"subjects": Subject.objects.order_by("department", "semester", "name"),
		"semester_choices": Subject.SEMESTER_CHOICES,
		"difficulty_choices": Course.DifficultyLevel.choices,
		"filters": {
			"q": search,
			"category": selected_category,
			"subject": selected_subject,
			"semester": selected_semester,
			"difficulty": selected_difficulty,
		},
	})


def course_detail(request, slug):
	course = get_object_or_404(
		Course.objects.select_related("category", "subject", "teacher"),
		slug=slug,
	)
	is_owner = request.user.is_authenticated and course.teacher_id == request.user.pk
	if course.status != Course.Status.PUBLISHED and not (
		is_owner and request.user.teacher_status == User.TeacherStatus.APPROVED
	) and not has_admin_access(request.user):
		raise PermissionDenied
	return render(request, "courses/course_detail.html", {
		"course": course,
		"lessons": course.study_materials.filter(
			status="published",
		).order_by("order", "created_at", "pk"),
		"can_manage": is_owner or has_admin_access(request.user),
		"enrollment": Enrollment.objects.filter(
			student=request.user, course=course,
		).exclude(status=Enrollment.Status.CANCELLED).first()
		if request.user.is_authenticated and request.user.role == User.Role.STUDENT
		else None,
	})


@role_required(User.Role.TEACHER)
def course_create(request):
	if request.method == "POST":
		form = CourseForm(request.POST, request.FILES)
		if form.is_valid():
			course = form.save(commit=False)
			course.teacher = request.user
			course.save()
			messages.success(request, "Course created successfully.")
			return redirect("courses:detail", slug=course.slug)
	else:
		form = CourseForm()
	return render(request, "courses/course_form.html", {
		"form": form,
		"subject_metadata": list(Subject.objects.values("pk", "department", "semester")),
		"page_title": "Create Course",
		"submit_label": "Create course",
	})


@role_required(User.Role.TEACHER)
def teacher_courses(request):
	courses = Course.objects.filter(teacher=request.user).select_related("category", "subject")
	search = request.GET.get("q", "").strip()
	status = request.GET.get("status", "")
	if search:
		courses = courses.filter(Q(title__icontains=search) | Q(subject__name__icontains=search))
	if status in Course.Status.values:
		courses = courses.filter(status=status)
	page = Paginator(courses, 12).get_page(request.GET.get("page"))
	return render(request, "courses/teacher_courses.html", {
		"courses": page,
		"search": search,
		"selected_status": status,
		"status_choices": Course.Status.choices,
	})


@role_required(User.Role.TEACHER)
def course_edit(request, slug):
	course = get_object_or_404(Course, slug=slug, teacher=request.user)
	if request.method == "POST":
		form = CourseForm(request.POST, request.FILES, instance=course)
		if form.is_valid():
			form.save()
			messages.success(request, "Course updated successfully.")
			return redirect("courses:detail", slug=course.slug)
	else:
		form = CourseForm(instance=course)
	return render(request, "courses/course_form.html", {
		"form": form,
		"course": course,
		"subject_metadata": list(Subject.objects.values("pk", "department", "semester")),
		"page_title": "Edit Course",
		"submit_label": "Save changes",
	})


@role_required(User.Role.TEACHER)
def course_delete(request, slug):
	course = get_object_or_404(Course, slug=slug, teacher=request.user)
	if request.method == "POST":
		try:
			course.delete()
		except ProtectedError:
			messages.error(request, "This course has learning records or materials and cannot be deleted. Archive it instead.")
			return redirect("courses:teacher_courses")
		messages.success(request, "Course deleted.")
		return redirect("courses:teacher_courses")
	return render(request, "courses/course_delete.html", {"course": course})


@role_required(User.Role.TEACHER)
@require_POST
def course_status(request, slug):
	course = get_object_or_404(Course, slug=slug, teacher=request.user)
	action = request.POST.get("action")
	status_by_action = {
		"publish": Course.Status.PUBLISHED,
		"unpublish": Course.Status.DRAFT,
		"archive": Course.Status.ARCHIVED,
	}
	new_status = status_by_action.get(action)
	if not new_status:
		messages.error(request, "Choose a valid course status action.")
	else:
		course.status = new_status
		course.save(update_fields=("status", "updated_at"))
		messages.success(request, f"Course {new_status}.")
	return redirect("courses:teacher_courses")
