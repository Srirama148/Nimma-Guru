from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from accounts.decorators import has_admin_access, role_required
from accounts.models import User
from materials.models import StudyMaterial

from .models import Course, Enrollment, LessonProgress
from .progress import completed_lesson_ids, with_progress


@require_POST
@role_required(User.Role.STUDENT)
def course_enroll(request, slug):
    course = get_object_or_404(Course, slug=slug)
    if course.status != Course.Status.PUBLISHED:
        raise PermissionDenied

    try:
        with transaction.atomic():
            enrollment, created = Enrollment.objects.get_or_create(
                student=request.user,
                course=course,
                defaults={"status": Enrollment.Status.ACTIVE},
            )
            if enrollment.status == Enrollment.Status.CANCELLED:
                enrollment.status = Enrollment.Status.ACTIVE
                enrollment.completed_at = None
                enrollment.save(update_fields=("status", "completed_at"))
                created = True
            enrollment.refresh_completion_status()
    except IntegrityError:
        enrollment = get_object_or_404(
            Enrollment,
            student=request.user,
            course=course,
        )
        created = False

    if created:
        messages.success(request, "You are enrolled. Start learning when you are ready.")
    else:
        messages.info(request, "You are already enrolled. Continue where you left off.")
    return redirect("courses:learn", slug=course.slug)


@role_required(User.Role.STUDENT)
def my_courses(request):
    selected_status = request.GET.get("status", "all")
    enrollments = with_progress(
        Enrollment.objects.filter(student=request.user).exclude(
            status=Enrollment.Status.CANCELLED,
        ).select_related(
            "course", "course__teacher", "course__subject",
        ),
    )
    if selected_status == Enrollment.Status.ACTIVE:
        enrollments = enrollments.filter(status=Enrollment.Status.ACTIVE)
    elif selected_status == Enrollment.Status.COMPLETED:
        enrollments = enrollments.filter(status=Enrollment.Status.COMPLETED)
    else:
        selected_status = "all"

    return render(request, "learning/my_courses.html", {
        "enrollments": enrollments,
        "selected_status": selected_status,
        "dashboard_role": "student",
        "dashboard_title": "My Courses",
    })


def _learning_context(request, course, enrollment, lesson_id=None, preview_mode=False):
    lessons = StudyMaterial.objects.filter(course=course)
    if not preview_mode:
        lessons = lessons.filter(status=StudyMaterial.Status.PUBLISHED)
    lessons = list(lessons.select_related("course", "subject").order_by("order", "created_at", "pk"))
    if lesson_id:
        selected_lesson = next((lesson for lesson in lessons if lesson.pk == lesson_id), None)
        if not selected_lesson:
            raise PermissionDenied
    else:
        selected_lesson = lessons[0] if lessons else None

    completed_ids = completed_lesson_ids(enrollment, lessons)
    for lesson in lessons:
        lesson.is_completed_by_student = lesson.pk in completed_ids
        lesson.lesson_number = lessons.index(lesson) + 1

    selected_index = lessons.index(selected_lesson) if selected_lesson else -1
    total = len(lessons) if not preview_mode else sum(
        lesson.status == StudyMaterial.Status.PUBLISHED for lesson in lessons
    )
    completed = len(completed_ids)
    return {
        "course": course,
        "lessons": lessons,
        "selected_lesson": selected_lesson,
        "previous_lesson": lessons[selected_index - 1] if selected_index > 0 else None,
        "next_lesson": lessons[selected_index + 1] if 0 <= selected_index < len(lessons) - 1 else None,
        "enrollment": enrollment,
        "completed_lesson_ids": completed_ids,
        "progress_percentage": min(100, round(completed * 100 / total)) if total else 0,
        "preview_mode": preview_mode,
    }


@login_required
def course_learn(request, slug):
    course = get_object_or_404(Course.objects.select_related("teacher"), slug=slug)
    if request.user.role == User.Role.STUDENT:
        enrollment = get_object_or_404(
            Enrollment.objects.exclude(status=Enrollment.Status.CANCELLED),
            student=request.user,
            course=course,
        )
    elif has_admin_access(request.user):
        enrollment = None
    else:
        raise PermissionDenied
    context = _learning_context(request, course, enrollment)
    return render(request, "learning/course_learning.html", context)


@login_required
def lesson_detail(request, slug, lesson_id):
    course = get_object_or_404(Course.objects.select_related("teacher"), slug=slug)
    if request.user.role == User.Role.STUDENT:
        enrollment = get_object_or_404(
            Enrollment.objects.exclude(status=Enrollment.Status.CANCELLED),
            student=request.user,
            course=course,
        )
    elif has_admin_access(request.user):
        enrollment = None
    else:
        raise PermissionDenied
    context = _learning_context(request, course, enrollment, lesson_id=lesson_id)
    return render(request, "learning/lesson_detail.html", context)


@login_required
def teacher_preview(request, slug, lesson_id=None):
    course = get_object_or_404(Course.objects.select_related("teacher"), slug=slug)
    is_owner = (
        request.user.role == User.Role.TEACHER
        and request.user.teacher_status == User.TeacherStatus.APPROVED
        and course.teacher_id == request.user.pk
    )
    if not is_owner and not has_admin_access(request.user):
        raise PermissionDenied
    context = _learning_context(request, course, None, lesson_id=lesson_id, preview_mode=True)
    return render(request, "learning/course_learning.html", context)


@require_POST
@role_required(User.Role.STUDENT)
def lesson_complete(request, lesson_id):
    lesson = get_object_or_404(
        StudyMaterial.objects.select_related("course"),
        pk=lesson_id,
        status=StudyMaterial.Status.PUBLISHED,
    )
    enrollment = get_object_or_404(
        Enrollment.objects.exclude(status=Enrollment.Status.CANCELLED),
        student=request.user,
        course=lesson.course,
    )
    progress, _ = LessonProgress.objects.get_or_create(
        enrollment=enrollment,
        lesson=lesson,
    )
    if not progress.is_completed:
        progress.is_completed = True
        progress.save(update_fields=("is_completed", "completed_at", "updated_at"))
    messages.success(request, "Lesson marked as completed.")
    return redirect("courses:lesson", slug=lesson.course.slug, lesson_id=lesson.pk)


@login_required
def course_progress(request, slug):
    course = get_object_or_404(Course.objects.select_related("teacher"), slug=slug)
    if request.user.role == User.Role.STUDENT:
        enrollment = get_object_or_404(
            with_progress(Enrollment.objects.exclude(status=Enrollment.Status.CANCELLED)),
            student=request.user,
            course=course,
        )
        lessons = list(StudyMaterial.objects.filter(
            course=course,
            status=StudyMaterial.Status.PUBLISHED,
        ).order_by("order", "created_at", "pk"))
        completed_ids = completed_lesson_ids(enrollment, lessons)
        return render(request, "learning/course_progress.html", {
            "course": course,
            "enrollment": enrollment,
            "lessons": lessons,
            "completed_lesson_ids": completed_ids,
            "student_view": True,
        })

    if not has_admin_access(request.user) and not (
        request.user.role == User.Role.TEACHER
        and request.user.teacher_status == User.TeacherStatus.APPROVED
        and course.teacher_id == request.user.pk
    ):
        raise PermissionDenied

    enrollments = with_progress(
        Enrollment.objects.filter(course=course).exclude(status=Enrollment.Status.CANCELLED)
        .select_related("student", "course"),
    )
    page = Paginator(enrollments, 20).get_page(request.GET.get("page"))
    return render(request, "learning/course_progress.html", {
        "course": course,
        "enrollments": page,
        "student_view": False,
    })