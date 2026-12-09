import json
import logging
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Avg, Count, Max, Min, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.decorators import role_required
from accounts.models import User
from courses.models import Course, Enrollment

from .models import ExamAnswer, ExamAssignment, ExamAttempt, ExamQuestion, ExamQuestionSet, Examination

logger = logging.getLogger(__name__)

VALID_ENROLLMENT_STATUSES = [Enrollment.Status.ACTIVE, Enrollment.Status.COMPLETED]
ACTIVE_ASSIGNMENT_STATUSES = [ExamAssignment.Status.PENDING, ExamAssignment.Status.ACTIVE]


def _teacher_owned_courses(user):
    return Course.objects.filter(teacher=user).select_related("subject", "category").order_by("title")


def _student_exams(user):
    return (
        Examination.objects.filter(
            status=Examination.Status.PUBLISHED,
            assignments__student=user,
            assignments__status__in=ACTIVE_ASSIGNMENT_STATUSES,
            course__enrollments__student=user,
            course__enrollments__status__in=VALID_ENROLLMENT_STATUSES,
        )
        .select_related("teacher", "course", "subject")
        .distinct()
        .order_by("-created_at", "-pk")
    )


def _exam_question_queryset(exam):
    question_set = exam.active_question_set
    if question_set and question_set.questions.exists():
        return question_set.questions.select_related().order_by("order", "pk")
    return exam.questions.select_related().order_by("order", "pk")


def _student_can_attempt(user, exam):
    if exam.status != Examination.Status.PUBLISHED:
        return False, "This examination is not currently published."
    if not Enrollment.objects.filter(student=user, course=exam.course, status__in=VALID_ENROLLMENT_STATUSES).exists():
        return False, "You must be enrolled in this course to take the examination."
    assignment = exam.assignments.filter(
        student=user,
        status__in=ACTIVE_ASSIGNMENT_STATUSES,
    ).first()
    if assignment is None:
        return False, "This examination has not been assigned to you."
    if exam.start_time and timezone.now() < exam.start_time:
        return False, "The examination is not open yet."
    if exam.end_time and timezone.now() > exam.end_time:
        return False, "The examination window has closed."
    if _exam_question_queryset(exam).count() == 0:
        return False, "This examination has no questions yet."
    current_attempts = exam.attempts.filter(student=user).count()
    if current_attempts >= exam.max_attempts:
        return False, "You have reached the maximum number of attempts for this examination."
    return True, ""


def _attempt_for_student(request, attempt_id):
    return get_object_or_404(
        ExamAttempt.objects.select_related("examination", "examination__course", "examination__subject", "student"),
        pk=attempt_id,
        student=request.user,
    )


def _normalize_text(value):
    return " ".join((value or "").strip().lower().replace("\n", " ").split())


def _normalize_multiple_select_answer(value):
    if not value:
        return set()
    return {item.strip().upper() for item in str(value).split(",") if item.strip()}


def _parse_match_pairs(value):
    try:
        data = value or []
        if isinstance(data, dict):
            return data.get("pairs", [])
        if isinstance(data, str):
            import json
            payload = json.loads(data)
            return payload.get("pairs", []) if isinstance(payload, dict) else []
        return list(data)
    except Exception:
        return []


def _finalize_attempt(attempt, *, auto=False):
    with transaction.atomic():
        attempt = ExamAttempt.objects.select_for_update().get(pk=attempt.pk)
        if attempt.status in {ExamAttempt.Status.SUBMITTED, ExamAttempt.Status.AUTO_SUBMITTED}:
            return attempt

        questions = list(attempt.examination.questions.all())
        answers_by_question = {item.question_id: item for item in attempt.answers.select_related("question").all()}
        total_marks = Decimal(sum(question.marks for question in questions))
        obtained_marks = Decimal("0")
        correct_answers = 0
        incorrect_answers = 0
        unanswered = 0

        for question in questions:
            answer = answers_by_question.get(question.pk)
            if answer is None:
                unanswered += 1
                continue

            selected_or_text = (answer.selected_answer or answer.answer_text or "").strip()
            if not selected_or_text:
                unanswered += 1
                continue

            is_correct = False
            if question.question_type in {ExamQuestion.QuestionType.MCQ, ExamQuestion.QuestionType.TRUE_FALSE}:
                is_correct = answer.selected_answer.upper() == str(question.correct_answer).upper()
            elif question.question_type == ExamQuestion.QuestionType.MULTIPLE_SELECT:
                selected = _normalize_multiple_select_answer(answer.selected_answer)
                correct = _normalize_multiple_select_answer(question.correct_answer)
                is_correct = selected and selected == correct
            elif question.question_type == ExamQuestion.QuestionType.FILL_IN_THE_BLANKS:
                acceptable = { _normalize_text(part) for part in str(question.answer_key or "").split("|") if part.strip() }
                is_correct = _normalize_text(answer.answer_text or answer.selected_answer) in acceptable if acceptable else False
            elif question.question_type == ExamQuestion.QuestionType.NUMERICAL:
                try:
                    tolerance = float(question.options.get("tolerance", 0)) if isinstance(question.options, dict) else 0.0
                    candidate = float(answer.answer_text or answer.selected_answer)
                    target = float(question.answer_key or 0)
                    is_correct = abs(candidate - target) <= tolerance
                except (TypeError, ValueError):
                    is_correct = False
            elif question.question_type == ExamQuestion.QuestionType.MATCH_THE_FOLLOWING:
                expected_pairs = _parse_match_pairs(question.options.get("pairs")) if isinstance(question.options, dict) else []
                submitted_pairs = _parse_match_pairs(answer.answer_text or answer.selected_answer)
                is_correct = submitted_pairs and submitted_pairs == expected_pairs
            elif question.question_type in {ExamQuestion.QuestionType.SHORT_ANSWER, ExamQuestion.QuestionType.LONG_ANSWER, ExamQuestion.QuestionType.DESCRIPTIVE}:
                is_correct = False

            if is_correct:
                correct_answers += 1
                answer.is_correct = True
                answer.awarded_marks = Decimal(str(question.marks))
                obtained_marks += Decimal(str(question.marks))
            else:
                incorrect_answers += 1
                answer.is_correct = False
                answer.awarded_marks = Decimal("0")
            answer.save(update_fields=["is_correct", "awarded_marks", "updated_at"])

        percentage = (obtained_marks / total_marks * Decimal("100")) if total_marks else Decimal("0")
        attempt.score = obtained_marks.quantize(Decimal("0.01"))
        attempt.percentage = percentage.quantize(Decimal("0.01"))
        if attempt.examination.passing_marks:
            attempt.passed = obtained_marks >= Decimal(str(attempt.examination.passing_marks))
        else:
            attempt.passed = percentage >= Decimal(str(attempt.examination.passing_percentage))
        attempt.status = ExamAttempt.Status.AUTO_SUBMITTED if auto else ExamAttempt.Status.SUBMITTED
        attempt.submitted_at = timezone.now()
        attempt.save(update_fields=["score", "percentage", "passed", "status", "submitted_at"])
        from certificates.services import issue_exam_certificate

        issue_exam_certificate(attempt)
        return attempt


@role_required(User.Role.STUDENT)
def exam_list(request):
    exams = _student_exams(request.user)
    return render(request, "examinations/exam_list.html", {
        "exams": exams,
    })


@role_required(User.Role.TEACHER)
def teacher_exams(request):
    exams = Examination.objects.filter(teacher=request.user).select_related("course", "subject").order_by("-created_at")
    return render(request, "examinations/teacher_exams.html", {
        "exams": exams,
    })


@role_required(User.Role.TEACHER)
def exam_create(request):
    courses = _teacher_owned_courses(request.user)
    if request.method == "POST":
        title = (request.POST.get("title") or "").strip()
        course_id = request.POST.get("course")
        description = (request.POST.get("description") or "").strip()
        instructions = (request.POST.get("instructions") or "").strip()
        exam_type = request.POST.get("exam_type", Examination.ExamType.CLASS_TEST)
        academic_year = (request.POST.get("academic_year") or "").strip()
        class_or_batch = (request.POST.get("class_or_batch") or "").strip()
        duration_minutes = request.POST.get("duration_minutes", "30").strip()
        total_marks = request.POST.get("total_marks", "0").strip()
        passing_marks = request.POST.get("passing_marks", "0").strip()
        passing_percentage = request.POST.get("passing_percentage", "50").strip()
        max_attempts = request.POST.get("max_attempts", "1").strip()
        start_time = request.POST.get("start_time") or None
        end_time = request.POST.get("end_time") or None
        status = request.POST.get("status", Examination.Status.DRAFT)
        negative_marking = request.POST.get("negative_marking") == "on"
        negative_marks_per_wrong_answer = request.POST.get("negative_marks_per_wrong_answer", "0").strip()
        randomize_options = request.POST.get("randomize_options") == "on"
        allow_review = request.POST.get("allow_review") == "on"
        show_results_immediately = request.POST.get("show_results_immediately") == "on"
        show_correct_answers_after_release = request.POST.get("show_correct_answers_after_release") == "on"
        allow_late_submission = request.POST.get("allow_late_submission") == "on"
        course = courses.filter(pk=course_id).first() if course_id else None
        if not title:
            messages.error(request, "Exam title is required.")
        elif course is None:
            messages.error(request, "Select a valid course you own.")
        else:
            try:
                duration_minutes = int(duration_minutes)
                total_marks = int(total_marks)
                passing_marks = int(passing_marks)
                passing_percentage = int(passing_percentage)
                max_attempts = int(max_attempts)
                negative_marks_per_wrong_answer = Decimal(negative_marks_per_wrong_answer)
            except (TypeError, ValueError):
                messages.error(request, "Numeric fields must contain valid values.")
                return render(request, "examinations/exam_form.html", {
                    "courses": courses,
                    "page_title": "Create Exam",
                })

            if duration_minutes < 1:
                messages.error(request, "Duration must be at least 1 minute.")
                return render(request, "examinations/exam_form.html", {"courses": courses, "page_title": "Create Exam"})
            if total_marks < 0:
                messages.error(request, "Total marks cannot be negative.")
                return render(request, "examinations/exam_form.html", {"courses": courses, "page_title": "Create Exam"})
            if passing_marks < 0:
                messages.error(request, "Passing marks cannot be negative.")
                return render(request, "examinations/exam_form.html", {"courses": courses, "page_title": "Create Exam"})
            if not 0 <= passing_percentage <= 100:
                messages.error(request, "Passing percentage must be between 0 and 100.")
                return render(request, "examinations/exam_form.html", {"courses": courses, "page_title": "Create Exam"})
            if max_attempts < 1:
                messages.error(request, "Maximum attempts must be at least 1.")
                return render(request, "examinations/exam_form.html", {"courses": courses, "page_title": "Create Exam"})
            if negative_marking and negative_marks_per_wrong_answer < 0:
                messages.error(request, "Negative marks cannot be negative.")
                return render(request, "examinations/exam_form.html", {"courses": courses, "page_title": "Create Exam"})

            exam = Examination.objects.create(
                title=title,
                description=description,
                instructions=instructions,
                teacher=request.user,
                course=course,
                subject=course.subject,
                semester=course.subject.semester,
                academic_year=academic_year,
                class_or_batch=class_or_batch,
                exam_type=exam_type,
                duration_minutes=duration_minutes,
                total_marks=total_marks,
                passing_marks=passing_marks or 0,
                passing_percentage=passing_percentage,
                start_time=timezone.datetime.strptime(start_time, "%Y-%m-%dT%H:%M") if start_time else None,
                end_time=timezone.datetime.strptime(end_time, "%Y-%m-%dT%H:%M") if end_time else None,
                status=status,
                max_attempts=max_attempts,
                negative_marking=negative_marking,
                negative_marks_per_wrong_answer=negative_marks_per_wrong_answer,
                shuffle_questions=False,
                randomize_options=randomize_options,
                allow_review=allow_review,
                show_results_immediately=show_results_immediately,
                show_correct_answers_after_release=show_correct_answers_after_release,
                allow_late_submission=allow_late_submission,
            )
            messages.success(request, "Examination created. Add questions to complete it.")
            return redirect("examinations:manage_questions", pk=exam.pk)

    return render(request, "examinations/exam_form.html", {
        "courses": courses,
        "page_title": "Create New Exam",
        "default_passing_percentage": 50,
        "exam_types": Examination.ExamType.choices,
    })


@role_required(User.Role.TEACHER)
def exam_manage(request, pk):
    exam = get_object_or_404(Examination.objects.select_related("course", "subject"), pk=pk, teacher=request.user)
    questions = exam.questions.select_related().order_by("order", "pk")
    selected_questions = _exam_question_queryset(exam)
    selected_total = sum(question.marks for question in selected_questions)

    if request.method == "POST":
        if request.POST.get("action") == "publish":
            if not questions.exists():
                messages.error(request, "Please add at least one question before publishing.")
                return redirect("examinations:manage_questions", pk=exam.pk)
            if not exam.title or not exam.course_id:
                messages.error(request, "Examination title and course are required before publishing.")
                return redirect("examinations:manage_questions", pk=exam.pk)
            if exam.duration_minutes < 1:
                messages.error(request, "Examination duration must be at least 1 minute.")
                return redirect("examinations:manage_questions", pk=exam.pk)
            if selected_total < 1:
                messages.error(request, "Select at least one valid question before publishing.")
                return redirect("examinations:manage_questions", pk=exam.pk)
            exam.total_marks = selected_total
            exam.status = Examination.Status.PUBLISHED
            exam.save(update_fields=["total_marks", "status", "updated_at"])
            question_set = exam.active_question_set or ExamQuestionSet.objects.create(exam=exam, title="Published Set", selected_count=selected_questions.count(), total_marks=selected_total, is_active=True)
            if not question_set.is_active:
                question_set.is_active = True
                question_set.save(update_fields=["is_active", "updated_at"])
            question_set.questions.set(list(selected_questions))
            question_set.selected_count = question_set.questions.count()
            question_set.total_marks = sum(question.marks for question in question_set.questions.all())
            question_set.save(update_fields=["selected_count", "total_marks", "updated_at"])
            messages.success(request, "Examination published successfully with the selected question set.")
            return redirect("examinations:manage_questions", pk=exam.pk)

        messages.error(request, "Unsupported action.")
        return redirect("examinations:manage_questions", pk=exam.pk)

    return render(request, "examinations/question_form.html", {
        "exam": exam,
        "questions": questions,
        "selected_questions": selected_questions,
        "selected_total": selected_total,
        "can_publish": questions.exists(),
        "question": None,
        "question_types": ExamQuestion.QuestionType.choices,
        "difficulty_choices": ExamQuestion.Difficulty.choices,
    })


@role_required(User.Role.TEACHER)
def exam_select_question_set(request, pk):
    exam = get_object_or_404(Examination.objects.select_related("course", "subject"), pk=pk, teacher=request.user)
    all_questions = exam.questions.select_related().order_by("order", "pk")
    available_count = all_questions.count()
    selected_set = exam.active_question_set
    selected_questions = list(selected_set.questions.all()) if selected_set else list(all_questions)
    selected_total = sum(question.marks for question in selected_questions)
    selected_ids = [str(question.pk) for question in selected_questions]
    question_count_options = [5, 10, 15, 20, available_count]
    if available_count > 20:
        question_count_options = sorted(set([5, 10, 15, 20, available_count]))

    if request.method == "POST":
        selection_mode = request.POST.get("selection_mode", "manual")
        custom_count = (request.POST.get("custom_question_count") or "").strip()
        question_count = request.POST.get("question_count", "all")
        if question_count == "custom" and custom_count:
            question_count = custom_count

        if question_count in {"", "all"}:
            chosen_questions = list(all_questions)
        else:
            try:
                target_count = int(question_count)
            except (TypeError, ValueError):
                messages.error(request, "Enter a valid question count.")
                return render(request, "examinations/exam_question_set.html", {
                    "exam": exam,
                    "all_questions": all_questions,
                    "selected_questions": selected_questions,
                    "selected_total": selected_total,
                    "selected_ids": selected_ids,
                    "available_count": available_count,
                    "question_count_options": question_count_options,
                })
            if target_count < 1 or target_count > available_count:
                messages.error(request, "The selected question count must be between 1 and the available question count.")
                return render(request, "examinations/exam_question_set.html", {
                    "exam": exam,
                    "all_questions": all_questions,
                    "selected_questions": selected_questions,
                    "selected_total": selected_total,
                    "selected_ids": selected_ids,
                    "available_count": available_count,
                    "question_count_options": question_count_options,
                })
            if selection_mode == "random":
                chosen_questions = list(all_questions.order_by("?")[:target_count])
            else:
                selected_ids_from_post = request.POST.getlist("selected_question_ids")
                queryset = all_questions.filter(pk__in=selected_ids_from_post)
                chosen_questions = list(queryset.order_by("order", "pk"))
                if len(chosen_questions) < target_count:
                    messages.error(request, "Select exactly the required number of questions for the exam.")
                    return render(request, "examinations/exam_question_set.html", {
                        "exam": exam,
                        "all_questions": all_questions,
                        "selected_questions": selected_questions,
                        "selected_total": selected_total,
                        "selected_ids": selected_ids,
                        "available_count": available_count,
                        "question_count_options": question_count_options,
                    })
                if len(chosen_questions) > target_count:
                    chosen_questions = chosen_questions[:target_count]

        if not chosen_questions:
            messages.error(request, "Please select at least one question for the examination.")
            return render(request, "examinations/exam_question_set.html", {
                "exam": exam,
                "all_questions": all_questions,
                "selected_questions": selected_questions,
                "selected_total": selected_total,
                "selected_ids": selected_ids,
                "available_count": available_count,
                "question_count_options": question_count_options,
            })

        exam.question_sets.update(is_active=False)
        question_set = ExamQuestionSet.objects.create(
            exam=exam,
            title=f"Question Set ({len(chosen_questions)} questions)",
            selection_mode=selection_mode,
            selected_count=len(chosen_questions),
            total_marks=sum(question.marks for question in chosen_questions),
            is_active=True,
        )
        question_set.questions.set([question.pk for question in chosen_questions])
        exam.total_marks = sum(question.marks for question in chosen_questions)
        exam.save(update_fields=["total_marks", "updated_at"])
        messages.success(request, f"Question set saved. {len(chosen_questions)} questions selected for {exam.title}.")
        return redirect("examinations:preview_exam", pk=exam.pk)

    return render(request, "examinations/exam_question_set.html", {
        "exam": exam,
        "all_questions": all_questions,
        "selected_questions": selected_questions,
        "selected_total": selected_total,
        "selected_ids": selected_ids,
        "available_count": available_count,
        "question_count_options": question_count_options,
    })


@role_required(User.Role.TEACHER)
def exam_preview(request, pk):
    exam = get_object_or_404(Examination.objects.select_related("course", "subject"), pk=pk, teacher=request.user)
    selected_questions = list(_exam_question_queryset(exam))
    return render(request, "examinations/exam_preview.html", {
        "exam": exam,
        "questions": selected_questions,
        "selected_count": len(selected_questions),
        "total_marks": sum(question.marks for question in selected_questions),
    })


@role_required(User.Role.TEACHER)
def exam_assign_students(request, pk):
    exam = get_object_or_404(Examination.objects.select_related("course", "subject"), pk=pk, teacher=request.user)
    enrolled_students = User.objects.filter(
        enrollments__course=exam.course,
    ).exclude(enrollments__status=Enrollment.Status.CANCELLED).distinct().order_by("first_name", "last_name", "username")
    assignments = {assignment.student_id: assignment for assignment in ExamAssignment.objects.filter(exam=exam).select_related("student")}

    assigned_student_ids = set(assignments)
    eligible_students = enrolled_students.exclude(pk__in=assigned_student_ids)
    assigned_students = enrolled_students.filter(pk__in=assigned_student_ids)

    eligible_rows = [{"student": student, "assignment": assignments.get(student.pk)} for student in eligible_students]
    assigned_rows = [{"student": student, "assignment": assignments.get(student.pk)} for student in assigned_students]

    if request.method == "POST":
        selected_student_ids = request.POST.getlist("student_ids")
        selected_set = set(int(student_id) for student_id in selected_student_ids if student_id.isdigit())
        if not selected_set:
            messages.error(request, "Select at least one student to assign.")
            return render(request, "examinations/exam_assign.html", {
                "exam": exam,
                "eligible_rows": eligible_rows,
                "assigned_rows": assigned_rows,
                "assignments": assignments,
            })

        created = 0
        skipped = 0
        valid_students = set(enrolled_students.filter(pk__in=selected_set).values_list("pk", flat=True))
        for student_id in sorted(valid_students):
            student = enrolled_students.filter(pk=student_id).first()
            if student is None:
                skipped += 1
                continue
            assignment, created_flag = ExamAssignment.objects.get_or_create(
                exam=exam,
                student=student,
                teacher=request.user,
                defaults={
                    "course": exam.course,
                    "status": ExamAssignment.Status.ACTIVE,
                    "assignment_date": timezone.now(),
                    "available_from": timezone.now(),
                    "deadline": timezone.now() + timedelta(minutes=exam.duration_minutes),
                },
            )
            assignment.course = exam.course
            assignment.teacher = request.user
            assignment.status = ExamAssignment.Status.ACTIVE
            assignment.available_from = assignment.available_from or timezone.now()
            assignment.deadline = assignment.deadline or (timezone.now() + timedelta(minutes=exam.duration_minutes))
            assignment.save()
            if created_flag:
                created += 1
            else:
                skipped += 1

        messages.success(request, f"Assignment saved for {created} student(s).")
        return redirect("examinations:assign_students", pk=exam.pk)

    return render(request, "examinations/exam_assign.html", {
        "exam": exam,
        "eligible_rows": eligible_rows,
        "assigned_rows": assigned_rows,
        "assignments": assignments,
        "selected_st_count": len(assignments),
    })


@role_required(User.Role.TEACHER)
def exam_results(request, pk):
    exam = get_object_or_404(Examination.objects.select_related("course", "subject"), pk=pk, teacher=request.user)
    attempts = ExamAttempt.objects.filter(examination=exam).select_related("student").order_by("-submitted_at", "-pk")
    return render(request, "examinations/teacher_submission_detail.html", {
        "exam": exam,
        "attempts": attempts,
    })


@role_required(User.Role.TEACHER)
def exam_question_edit(request, pk, question_id=None):
    exam = get_object_or_404(Examination.objects.select_related("course", "subject"), pk=pk, teacher=request.user)
    question = None
    if question_id:
        question = get_object_or_404(ExamQuestion, pk=question_id, examination=exam)

    if request.method == "POST":
        question_type = request.POST.get("question_type", ExamQuestion.QuestionType.MCQ)
        valid_question_types = {choice[0] for choice in ExamQuestion.QuestionType.choices}
        if question_type not in valid_question_types:
            messages.error(request, "Choose a valid question type.")
            return render(request, "examinations/question_form.html", {
                "exam": exam,
                "question": question,
                "questions": exam.questions.all(),
                "question_types": ExamQuestion.QuestionType.choices,
                "difficulty_choices": ExamQuestion.Difficulty.choices,
            })
        question_text = (request.POST.get("question_text") or "").strip()
        if question_type == ExamQuestion.QuestionType.MCQ:
            option_a = (request.POST.get("option_a") or "").strip()
            option_b = (request.POST.get("option_b") or "").strip()
            option_c = (request.POST.get("option_c") or "").strip()
            option_d = (request.POST.get("option_d") or "").strip()
            correct_answer = (request.POST.get("mcq_correct_answer") or request.POST.get("correct_answer") or "").upper()
        elif question_type == ExamQuestion.QuestionType.MULTIPLE_SELECT:
            option_a = (request.POST.get("ms_option_a") or request.POST.get("option_a") or "").strip()
            option_b = (request.POST.get("ms_option_b") or request.POST.get("option_b") or "").strip()
            option_c = (request.POST.get("ms_option_c") or request.POST.get("option_c") or "").strip()
            option_d = (request.POST.get("ms_option_d") or request.POST.get("option_d") or "").strip()
            selected = []
            for field_name in ("multiple_select_correct_answer", "correct_answer"):
                selected.extend(request.POST.getlist(field_name))
            if not selected:
                combined = request.POST.get("multiple_select_correct_answer") or request.POST.get("correct_answer") or ""
                selected = [part.strip() for part in str(combined).replace(",", " ").split() if part.strip()]
            correct_answer = "".join(sorted(set(item.upper() for item in selected if item))).strip()
        elif question_type == ExamQuestion.QuestionType.TRUE_FALSE:
            option_a = (request.POST.get("true_false_option_true") or request.POST.get("option_a") or "").strip()
            option_b = (request.POST.get("true_false_option_false") or request.POST.get("option_b") or "").strip()
            option_c = ""
            option_d = ""
            correct_answer = (request.POST.get("true_false_correct_answer") or request.POST.get("correct_answer") or "").upper()
        else:
            option_a = (request.POST.get("option_a") or "").strip()
            option_b = (request.POST.get("option_b") or "").strip()
            option_c = (request.POST.get("option_c") or "").strip()
            option_d = (request.POST.get("option_d") or "").strip()
            correct_answer = (request.POST.get("correct_answer") or "").upper()
        answer_key = (request.POST.get("answer_key") or "").strip()
        marks = request.POST.get("marks", "1").strip()
        negative_marks = request.POST.get("negative_marks", "0").strip()
        difficulty = request.POST.get("difficulty", ExamQuestion.Difficulty.MEDIUM)
        explanation = (request.POST.get("explanation") or "").strip()

        try:
            marks = int(marks)
            negative_marks = Decimal(negative_marks)
        except (TypeError, ValueError, InvalidOperation):
            messages.error(request, "Marks and negative marks must be valid numbers.")
            return render(request, "examinations/question_form.html", {
                "exam": exam,
                "question": question,
                "questions": exam.questions.all(),
                "question_types": ExamQuestion.QuestionType.choices,
                "difficulty_choices": ExamQuestion.Difficulty.choices,
            })

        if marks < 1:
            messages.error(request, "Each question must carry at least 1 mark.")
            return render(request, "examinations/question_form.html", {
                "exam": exam,
                "question": question,
                "questions": exam.questions.all(),
                "question_types": ExamQuestion.QuestionType.choices,
                "difficulty_choices": ExamQuestion.Difficulty.choices,
            })
        if negative_marks < 0:
            messages.error(request, "Negative marks cannot be negative.")
            return render(request, "examinations/question_form.html", {
                "exam": exam,
                "question": question,
                "questions": exam.questions.all(),
                "question_types": ExamQuestion.QuestionType.choices,
                "difficulty_choices": ExamQuestion.Difficulty.choices,
            })

        if not question_text:
            messages.error(request, "Question text is required.")
            return render(request, "examinations/question_form.html", {
                "exam": exam,
                "question": question,
                "questions": exam.questions.all(),
                "question_types": ExamQuestion.QuestionType.choices,
                "difficulty_choices": ExamQuestion.Difficulty.choices,
            })

        question_options = {}
        if question_type == ExamQuestion.QuestionType.MCQ:
            if not all((option_a, option_b, option_c, option_d)):
                messages.error(request, "Multiple choice questions require Option A, B, C and D to be filled.")
                return render(request, "examinations/question_form.html", {"exam": exam, "question": question, "questions": exam.questions.all(), "question_types": ExamQuestion.QuestionType.choices, "difficulty_choices": ExamQuestion.Difficulty.choices})
            if correct_answer not in {"A", "B", "C", "D"}:
                messages.error(request, "Select exactly one correct answer for the multiple choice question.")
                return render(request, "examinations/question_form.html", {"exam": exam, "question": question, "questions": exam.questions.all(), "question_types": ExamQuestion.QuestionType.choices, "difficulty_choices": ExamQuestion.Difficulty.choices})
        elif question_type == ExamQuestion.QuestionType.MULTIPLE_SELECT:
            if not all((option_a, option_b, option_c, option_d)):
                messages.error(request, "Multiple select questions require all answer options to be filled.")
                return render(request, "examinations/question_form.html", {"exam": exam, "question": question, "questions": exam.questions.all(), "question_types": ExamQuestion.QuestionType.choices, "difficulty_choices": ExamQuestion.Difficulty.choices})
            selected = []
            for field_name in ("multiple_select_correct_answer", "correct_answer"):
                selected.extend(request.POST.getlist(field_name))
            if not selected:
                combined = request.POST.get("multiple_select_correct_answer") or request.POST.get("correct_answer") or ""
                selected = [part.strip() for part in str(combined).replace(",", " ").split() if part.strip()]
            selected = [item.upper() for item in selected if item]
            if len(selected) < 2:
                messages.error(request, "Select at least two correct answers for the multiple select question.")
                return render(request, "examinations/question_form.html", {"exam": exam, "question": question, "questions": exam.questions.all(), "question_types": ExamQuestion.QuestionType.choices, "difficulty_choices": ExamQuestion.Difficulty.choices})
            correct_answer = ",".join(sorted(set(selected)))
        elif question_type == ExamQuestion.QuestionType.TRUE_FALSE:
            option_a = option_a or "True"
            option_b = option_b or "False"
            option_c = ""
            option_d = ""
            if correct_answer.upper() not in {"TRUE", "FALSE"}:
                messages.error(request, "Select True or False as the correct answer.")
                return render(request, "examinations/question_form.html", {
                    "exam": exam,
                    "question": question,
                    "questions": exam.questions.all(),
                    "question_types": ExamQuestion.QuestionType.choices,
                    "difficulty_choices": ExamQuestion.Difficulty.choices,
                })
            correct_answer = correct_answer.upper()
        elif question_type == ExamQuestion.QuestionType.FILL_IN_THE_BLANKS:
            if not answer_key:
                messages.error(request, "Provide the expected answer for the fill-in-the-blanks question.")
                return render(request, "examinations/question_form.html", {"exam": exam, "question": question, "questions": exam.questions.all(), "question_types": ExamQuestion.QuestionType.choices, "difficulty_choices": ExamQuestion.Difficulty.choices})
            correct_answer = answer_key
        elif question_type in {ExamQuestion.QuestionType.SHORT_ANSWER, ExamQuestion.QuestionType.LONG_ANSWER, ExamQuestion.QuestionType.DESCRIPTIVE}:
            if not answer_key:
                messages.error(request, "Provide the answer guidelines or expected answer for this question type.")
                return render(request, "examinations/question_form.html", {"exam": exam, "question": question, "questions": exam.questions.all(), "question_types": ExamQuestion.QuestionType.choices, "difficulty_choices": ExamQuestion.Difficulty.choices})
            correct_answer = answer_key
        elif question_type == ExamQuestion.QuestionType.MATCH_THE_FOLLOWING:
            left_items = request.POST.getlist("match_left")
            right_items = request.POST.getlist("match_right")
            pairs = []
            for left, right in zip(left_items, right_items):
                if left and right:
                    pairs.append({"left": left.strip(), "right": right.strip()})
            if not pairs:
                messages.error(request, "Add at least one valid matching pair.")
                return render(request, "examinations/question_form.html", {"exam": exam, "question": question, "questions": exam.questions.all(), "question_types": ExamQuestion.QuestionType.choices, "difficulty_choices": ExamQuestion.Difficulty.choices})
            question_options["pairs"] = pairs
            correct_answer = "|".join(f"{pair['left']}={pair['right']}" for pair in pairs)
        elif question_type == ExamQuestion.QuestionType.NUMERICAL:
            if not answer_key:
                messages.error(request, "Provide a valid numerical answer for this question.")
                return render(request, "examinations/question_form.html", {"exam": exam, "question": question, "questions": exam.questions.all(), "question_types": ExamQuestion.QuestionType.choices, "difficulty_choices": ExamQuestion.Difficulty.choices})
            try:
                float(answer_key)
            except ValueError:
                messages.error(request, "Numerical questions require a valid numeric answer.")
                return render(request, "examinations/question_form.html", {"exam": exam, "question": question, "questions": exam.questions.all(), "question_types": ExamQuestion.QuestionType.choices, "difficulty_choices": ExamQuestion.Difficulty.choices})
            tolerance = request.POST.get("numerical_tolerance", "0").strip()
            try:
                tolerance = float(tolerance)
            except ValueError:
                tolerance = 0.0
            if tolerance < 0:
                messages.error(request, "Tolerance cannot be negative.")
                return render(request, "examinations/question_form.html", {"exam": exam, "question": question, "questions": exam.questions.all(), "question_types": ExamQuestion.QuestionType.choices, "difficulty_choices": ExamQuestion.Difficulty.choices})
            question_options["tolerance"] = tolerance
            correct_answer = answer_key

        payload = {
            "examination": exam,
            "question_type": question_type,
            "question_text": question_text,
            "option_a": option_a,
            "option_b": option_b,
            "option_c": option_c,
            "option_d": option_d,
            "correct_answer": correct_answer,
            "answer_key": answer_key,
            "marks": marks,
            "negative_marks": negative_marks,
            "difficulty": difficulty,
            "explanation": explanation,
            "options": question_options or (question.options if question is not None else {}),
            "order": question.order if question is not None else exam.questions.count() + 1,
        }

        if question is None:
            question = ExamQuestion.objects.create(**payload)
            messages.success(request, "Question added successfully.")
        else:
            for field, value in payload.items():
                setattr(question, field, value)
            question.save()
            messages.success(request, "Question updated successfully.")

        exam.total_marks = sum(item.marks for item in exam.questions.all())
        exam.save(update_fields=["total_marks", "updated_at"])
        return redirect("examinations:manage_questions", pk=exam.pk)

    return render(request, "examinations/question_form.html", {
        "exam": exam,
        "question": question,
        "questions": exam.questions.all(),
        "question_types": ExamQuestion.QuestionType.choices,
        "difficulty_choices": ExamQuestion.Difficulty.choices,
    })


@role_required(User.Role.TEACHER)
@require_POST
def exam_question_delete(request, pk, question_id):
    exam = get_object_or_404(Examination, pk=pk, teacher=request.user)
    question = get_object_or_404(ExamQuestion, pk=question_id, examination=exam)
    question.delete()
    for idx, item in enumerate(exam.questions.order_by("order", "pk"), start=1):
        item.order = idx
        item.save(update_fields=["order"])
    exam.total_marks = sum(item.marks for item in exam.questions.all())
    exam.save(update_fields=["total_marks", "updated_at"])
    messages.success(request, "Question deleted.")
    return redirect("examinations:manage_questions", pk=exam.pk)


@role_required(User.Role.STUDENT)
def exam_instructions(request, pk):
    exam = get_object_or_404(Examination.objects.select_related("course", "subject", "teacher"), pk=pk)
    active_assignment = exam.assignments.filter(student=request.user, status__in=ACTIVE_ASSIGNMENT_STATUSES).first()
    has_valid_enrollment = Enrollment.objects.filter(
        student=request.user,
        course=exam.course,
        status__in=VALID_ENROLLMENT_STATUSES,
    ).exists()

    if not has_valid_enrollment:
        logger.warning(
            "Exam instructions denied: user_id=%s exam_id=%s course_id=%s reason=missing_valid_enrollment",
            request.user.id,
            exam.pk,
            exam.course_id,
        )
        raise PermissionDenied("You are not enrolled in this course.")
    if active_assignment is None:
        logger.warning(
            "Exam instructions denied: user_id=%s exam_id=%s course_id=%s assignment_status=none reason=assignment_not_found",
            request.user.id,
            exam.pk,
            exam.course_id,
        )
        raise PermissionDenied("This examination has not been assigned to you.")
    if exam.status != Examination.Status.PUBLISHED:
        logger.warning(
            "Exam instructions denied: user_id=%s exam_id=%s assignment_id=%s reason=exam_not_published_status=%s",
            request.user.id,
            exam.pk,
            active_assignment.pk,
            exam.status,
        )
        raise PermissionDenied("This examination is not currently published.")
    if exam.start_time and timezone.now() < exam.start_time:
        logger.warning(
            "Exam instructions denied: user_id=%s exam_id=%s assignment_id=%s reason=not_open_yet",
            request.user.id,
            exam.pk,
            active_assignment.pk,
        )
        raise PermissionDenied("This examination is not open yet.")
    if exam.end_time and timezone.now() > exam.end_time:
        logger.warning(
            "Exam instructions denied: user_id=%s exam_id=%s assignment_id=%s reason=window_closed",
            request.user.id,
            exam.pk,
            active_assignment.pk,
        )
        raise PermissionDenied("The examination window has closed.")
    attempts_count = exam.attempts.filter(student=request.user).count()
    if attempts_count >= exam.max_attempts:
        logger.warning(
            "Exam instructions denied: user_id=%s exam_id=%s assignment_id=%s reason=max_attempts_reached attempts=%s max=%s",
            request.user.id,
            exam.pk,
            active_assignment.pk,
            attempts_count,
            exam.max_attempts,
        )
        messages.error(request, "You have used all attempts for this examination.")
        return redirect("examinations:exam_list")
    return render(request, "examinations/exam_instructions.html", {"exam": exam, "assignment": active_assignment})


@role_required(User.Role.STUDENT)
@require_POST
def exam_start(request, pk):
    exam = get_object_or_404(Examination.objects.select_related("course", "subject"), pk=pk)
    allowed, message = _student_can_attempt(request.user, exam)
    if not allowed:
        logger.warning(
            "Exam start denied: user_id=%s exam_id=%s course_id=%s reason=%s",
            request.user.id,
            exam.pk,
            exam.course_id,
            message,
        )
        messages.error(request, message)
        return redirect("examinations:exam_list")

    assignment = ExamAssignment.objects.filter(exam=exam, student=request.user, status__in=ACTIVE_ASSIGNMENT_STATUSES).first()
    existing_attempt = exam.attempts.filter(student=request.user, status=ExamAttempt.Status.IN_PROGRESS).first()
    if existing_attempt:
        return redirect("examinations:attempt", attempt_id=existing_attempt.pk)

    started_at = timezone.now()
    expires_at = started_at + timedelta(minutes=exam.duration_minutes)
    attempt = ExamAttempt.objects.create(
        examination=exam,
        assignment=assignment,
        student=request.user,
        started_at=started_at,
        expires_at=expires_at,
        status=ExamAttempt.Status.IN_PROGRESS,
    )
    logger.info(
        "Exam attempt started: user_id=%s exam_id=%s assignment_id=%s attempt_id=%s",
        request.user.id,
        exam.pk,
        assignment.pk if assignment else None,
        attempt.pk,
    )
    return redirect("examinations:attempt", attempt_id=attempt.pk)


@role_required(User.Role.STUDENT)
def exam_attempt(request, attempt_id):
    attempt = get_object_or_404(
        ExamAttempt.objects.select_related("examination", "examination__course", "examination__subject", "student"),
        pk=attempt_id,
        student=request.user,
    )

    if attempt.status in {ExamAttempt.Status.SUBMITTED, ExamAttempt.Status.AUTO_SUBMITTED}:
        return redirect("examinations:result", attempt_id=attempt.pk)

    if attempt.is_expired:
        _finalize_attempt(attempt, auto=True)
        return redirect("examinations:result", attempt_id=attempt.pk)

    questions = list(_exam_question_queryset(attempt.examination))
    question_filter = request.GET.get("filter", "all")
    current_question_id = request.GET.get("question_id")
    current_question = questions[0] if questions else None
    if current_question_id:
        current_question = next((q for q in questions if str(q.pk) == current_question_id), current_question)

    if question_filter == "answered":
        questions = [q for q in questions if attempt.answers.filter(question=q, selected_answer__in=("A", "B", "C", "D")).exists()]
    elif question_filter == "unanswered":
        questions = [q for q in questions if not attempt.answers.filter(question=q, selected_answer__in=("A", "B", "C", "D")).exists()]
    elif question_filter == "bookmarked":
        questions = [q for q in questions if attempt.answers.filter(question=q, is_bookmarked=True).exists()]

    answer_map = {answer.question_id: answer for answer in attempt.answers.select_related("question").all()}
    current_answer = answer_map.get(current_question.pk) if current_question else None
    current_index = questions.index(current_question) if current_question in questions else 0
    prev_question = questions[current_index - 1] if current_index > 0 else None
    next_question = questions[current_index + 1] if current_index + 1 < len(questions) else None
    return render(request, "examinations/exam_attempt.html", {
        "attempt": attempt,
        "exam": attempt.examination,
        "questions": questions,
        "question_filter": question_filter,
        "current_question": current_question,
        "current_answer": current_answer,
        "answer_map": answer_map,
        "current_index": current_index,
        "prev_question": prev_question,
        "next_question": next_question,
        "answered_count": attempt.answered_count,
        "unanswered_count": attempt.unanswered_count,
        "bookmarked_count": attempt.answers.filter(is_bookmarked=True).count(),
        "progress_percentage": ((attempt.answered_count / max(attempt.total_questions, 1)) * 100) if attempt.total_questions else 0,
    })


@role_required(User.Role.STUDENT)
@require_POST
def exam_save_answer(request, attempt_id):
    attempt = _attempt_for_student(request, attempt_id)
    if attempt.is_expired:
        _finalize_attempt(attempt, auto=True)
        return redirect("examinations:result", attempt_id=attempt.pk)

    question_id = request.POST.get("question_id")
    question = get_object_or_404(ExamQuestion, pk=question_id, examination=attempt.examination)
    bookmark = request.POST.get("bookmark") == "1"

    selected_answer = request.POST.get("selected_answer")
    answer_text = request.POST.get("answer_text")
    if selected_answer is not None:
        selected_answer = str(selected_answer).upper()
    if question.question_type == ExamQuestion.QuestionType.MULTIPLE_SELECT:
        values = request.POST.getlist("selected_answer")
        selected_answer = ",".join(sorted({item.upper() for item in values if item}))
    elif question.question_type == ExamQuestion.QuestionType.TRUE_FALSE:
        selected_answer = str(selected_answer or "").upper()
    elif question.question_type in {ExamQuestion.QuestionType.MCQ, ExamQuestion.QuestionType.MATCH_THE_FOLLOWING}:
        if selected_answer and selected_answer not in {"A", "B", "C", "D"}:
            messages.error(request, "Choose a valid answer option.")
            return redirect("examinations:attempt", attempt_id=attempt.pk)
    elif question.question_type == ExamQuestion.QuestionType.MATCH_THE_FOLLOWING:
        match_left = request.POST.getlist("match_left")
        match_right = request.POST.getlist("match_right")
        pairs = [{"left": left, "right": right} for left, right in zip(match_left, match_right) if left and right]
        if pairs:
            selected_answer = json.dumps({"pairs": pairs})
            answer_text = selected_answer

    answer, _ = ExamAnswer.objects.get_or_create(attempt=attempt, question=question)
    answer.selected_answer = selected_answer or ""
    answer.answer_text = answer_text or ""
    answer.is_bookmarked = bookmark

    if question.question_type in {ExamQuestion.QuestionType.MCQ, ExamQuestion.QuestionType.TRUE_FALSE}:
        answer.is_correct = question.correct_answer and str(answer.selected_answer).upper() == str(question.correct_answer).upper()
        answer.awarded_marks = Decimal(str(question.marks)) if answer.is_correct else Decimal("0")
    elif question.question_type == ExamQuestion.QuestionType.MULTIPLE_SELECT:
        selected = _normalize_multiple_select_answer(answer.selected_answer)
        correct = _normalize_multiple_select_answer(question.correct_answer)
        answer.is_correct = bool(selected) and selected == correct
        answer.awarded_marks = Decimal(str(question.marks)) if answer.is_correct else Decimal("0")
    elif question.question_type == ExamQuestion.QuestionType.FILL_IN_THE_BLANKS:
        answer.is_correct = bool(answer.answer_text) and _normalize_text(answer.answer_text) in { _normalize_text(part) for part in str(question.answer_key or "").split("|") if part.strip() }
        answer.awarded_marks = Decimal(str(question.marks)) if answer.is_correct else Decimal("0")
    elif question.question_type == ExamQuestion.QuestionType.NUMERICAL:
        try:
            tolerance = float(question.options.get("tolerance", 0)) if isinstance(question.options, dict) else 0.0
            candidate = float(answer.answer_text or answer.selected_answer)
            target = float(question.answer_key or 0)
            answer.is_correct = abs(candidate - target) <= tolerance
        except (TypeError, ValueError):
            answer.is_correct = False
        answer.awarded_marks = Decimal(str(question.marks)) if answer.is_correct else Decimal("0")
    else:
        answer.is_correct = False
        answer.awarded_marks = Decimal("0")

    answer.save()
    messages.success(request, "Your answer has been saved.")
    redirect_url = redirect("examinations:attempt", attempt_id=attempt.pk)
    redirect_url["Location"] = f"{redirect_url['Location']}?question_id={question.pk}"
    return redirect_url


@role_required(User.Role.STUDENT)
@require_POST
def exam_submit(request, attempt_id):
    attempt = _attempt_for_student(request, attempt_id)
    if attempt.is_expired:
        _finalize_attempt(attempt, auto=True)
        return redirect("examinations:result", attempt_id=attempt.pk)
    attempt = _finalize_attempt(attempt, auto=False)
    messages.success(request, "Your examination has been submitted successfully.")
    return redirect("examinations:result", attempt_id=attempt.pk)


@role_required(User.Role.STUDENT)
def exam_result(request, attempt_id):
    attempt = get_object_or_404(
        ExamAttempt.objects.select_related("examination", "examination__course", "examination__subject", "student"),
        pk=attempt_id,
        student=request.user,
    )
    if attempt.status == ExamAttempt.Status.IN_PROGRESS:
        return redirect("examinations:attempt", attempt_id=attempt.pk)
    if attempt.status in {ExamAttempt.Status.SUBMITTED, ExamAttempt.Status.AUTO_SUBMITTED}:
        from certificates.services import issue_exam_certificate

        issue_exam_certificate(attempt)
    if attempt.is_expired and attempt.status == ExamAttempt.Status.IN_PROGRESS:
        attempt = _finalize_attempt(attempt, auto=True)

    questions = list(_exam_question_queryset(attempt.examination))
    answer_map = {answer.question_id: answer for answer in attempt.answers.select_related("question").all()}
    correct_answers = sum(1 for q in questions if answer_map.get(q.pk) and answer_map[q.pk].selected_answer == q.correct_answer)
    incorrect_answers = sum(1 for q in questions if answer_map.get(q.pk) and answer_map[q.pk].selected_answer not in ("", None) and answer_map[q.pk].selected_answer != q.correct_answer)
    unanswered = sum(1 for q in questions if not answer_map.get(q.pk) or not answer_map[q.pk].selected_answer)
    return render(request, "examinations/exam_result.html", {
        "attempt": attempt,
        "exam": attempt.examination,
        "correct_answers": correct_answers,
        "incorrect_answers": incorrect_answers,
        "unanswered": unanswered,
        "questions": questions,
        "answer_map": answer_map,
        "show_review": attempt.examination.show_results_immediately,
    })


@role_required(User.Role.STUDENT)
def exam_history(request):
    attempts = (
        ExamAttempt.objects.filter(student=request.user)
        .select_related("examination", "examination__course", "examination__subject")
        .order_by("-started_at")
    )
    return render(request, "examinations/exam_history.html", {"attempts": attempts})


@role_required(User.Role.STUDENT)
def exam_analytics(request):
    attempts = ExamAttempt.objects.filter(student=request.user, status__in={ExamAttempt.Status.SUBMITTED, ExamAttempt.Status.AUTO_SUBMITTED})
    total_attempts = attempts.count()
    average_percentage = attempts.aggregate(avg=Avg("percentage"))["avg"] or 0
    highest_percentage = attempts.aggregate(max=Max("percentage"))["max"] or 0
    passed = attempts.filter(passed=True).count()
    failed = attempts.filter(passed=False).count()
    recent = list(attempts.order_by("-submitted_at")[:5])
    return render(request, "examinations/exam_analytics.html", {
        "total_attempts": total_attempts,
        "average_percentage": float(average_percentage),
        "highest_percentage": float(highest_percentage),
        "passed": passed,
        "failed": failed,
        "recent": recent,
    })


@role_required(User.Role.TEACHER)
def teacher_analytics(request):
    exams = Examination.objects.filter(teacher=request.user)
    created = exams.count()
    attempts = ExamAttempt.objects.filter(examination__teacher=request.user)
    total_attempts = attempts.count()
    average_marks = attempts.aggregate(avg=Avg("score"))["avg"] or 0
    pass_rate = 0
    if total_attempts:
        pass_rate = (attempts.filter(passed=True).count() / total_attempts) * 100
    best_score = attempts.aggregate(max=Max("score"))["max"] or 0
    lowest_score = attempts.aggregate(min=Min("score"))["min"] or 0
    course_stats = (
        Examination.objects.filter(teacher=request.user)
        .values("course__title")
        .annotate(total_attempts=Count("attempts"), avg_score=Avg("attempts__score"))
    )
    return render(request, "examinations/exam_analytics.html", {
        "overview": {
            "created": created,
            "total_attempts": total_attempts,
            "average_marks": float(average_marks),
            "pass_rate": float(pass_rate),
            "best_score": float(best_score),
            "lowest_score": float(lowest_score),
        },
        "course_stats": list(course_stats),
        "role": "teacher",
    })


@role_required(User.Role.ADMIN)
def admin_analytics(request):
    total_exams = Examination.objects.count()
    published = Examination.objects.filter(status=Examination.Status.PUBLISHED).count()
    total_attempts = ExamAttempt.objects.filter(status__in={ExamAttempt.Status.SUBMITTED, ExamAttempt.Status.AUTO_SUBMITTED}).count()
    pass_rate = 0
    if total_attempts:
        pass_rate = (ExamAttempt.objects.filter(status__in={ExamAttempt.Status.SUBMITTED, ExamAttempt.Status.AUTO_SUBMITTED}, passed=True).count() / total_attempts) * 100
    stats = Examination.objects.values("title", "course__title").annotate(total_attempts=Count("attempts"), pass_count=Count("attempts", filter=Q(attempts__passed=True)))
    return render(request, "examinations/exam_analytics.html", {
        "overview": {
            "total_exams": total_exams,
            "published": published,
            "total_attempts": total_attempts,
            "overall_pass_rate": float(pass_rate),
        },
        "stats": list(stats),
        "role": "admin",
    })
