from datetime import timedelta
from datetime import datetime

from django.core.paginator import Paginator
from django.db.models import Avg, CharField, Count, Func, Max, Min, Q, Sum
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from courses.models import Course
from materials.models import StudyMaterial
from courses.models import Enrollment
from courses.progress import with_progress
from ai_assistant.models import (
	AIQuiz, AIQuizAttempt, AIGeneratedNote, ChatConversation, GeneratedAnswer, QuestionPaper,
)
from examinations.models import ExamAssignment, ExamAttempt, Examination


def get_student_dashboard_data(user):
	published_courses = Course.objects.filter(status=Course.Status.PUBLISHED)
	enrollments = with_progress(
		Enrollment.objects.filter(student=user).exclude(status=Enrollment.Status.CANCELLED)
		.select_related("course", "course__teacher", "course__subject", "course__category"),
	)
	enrollment_totals = enrollments.aggregate(
		total_lessons=Sum("available_lessons_count"),
		completed_lessons=Sum("completed_lessons_count"),
	)
	total_lessons = enrollment_totals["total_lessons"] or 0
	completed_lessons = enrollment_totals["completed_lessons"] or 0
	overall_progress = round(completed_lessons * 100 / total_lessons) if total_lessons else 0
	recent_completions = user.enrollments.filter(
		lesson_progress__is_completed=True,
	).values("lesson_progress__lesson__title", "lesson_progress__updated_at").order_by(
		"-lesson_progress__updated_at",
	)[:5]
	recent_materials = StudyMaterial.objects.filter(
		status=StudyMaterial.Status.PUBLISHED,
	).select_related("course", "subject", "uploaded_by")[:5]
	quiz_attempts = AIQuizAttempt.objects.filter(student=user)
	quiz_stats = quiz_attempts.aggregate(
		total=Count("pk"),
		average=Avg("percentage"),
		best=Max("percentage"),
	)
	average_quiz_percentage = (
		f"{quiz_stats['average']:.1f}%"
		if quiz_stats["average"] is not None else "—"
	)
	best_quiz_percentage = (
		f"{quiz_stats['best']:.1f}%"
		if quiz_stats["best"] is not None else "—"
	)
	valid_enrollment_statuses = [Enrollment.Status.ACTIVE, Enrollment.Status.COMPLETED]
	assigned_assignments = ExamAssignment.objects.filter(
		student=user,
		status__in=[ExamAssignment.Status.PENDING, ExamAssignment.Status.ACTIVE],
	).select_related(
		"exam",
		"exam__course",
		"exam__subject",
		"exam__teacher",
	).order_by("-assignment_date", "-pk")
	attempts_by_exam = {}
	for attempt in ExamAttempt.objects.filter(student=user).select_related("examination").order_by("-started_at", "-pk"):
		attempts_by_exam.setdefault(attempt.examination_id, attempt)
	my_examinations = {"available": [], "upcoming": [], "completed": []}
	for assignment in assigned_assignments:
		exam = assignment.exam
		if exam.status != Examination.Status.PUBLISHED:
			continue
		if not Enrollment.objects.filter(student=user, course=exam.course, status__in=valid_enrollment_statuses).exists():
			continue
		latest_attempt = attempts_by_exam.get(exam.pk)
		if latest_attempt is None:
			attempt_status = "Not started"
			action_label = "Start Exam"
			action_url = reverse("examinations:instructions", args=(exam.pk,))
		elif latest_attempt.status == ExamAttempt.Status.IN_PROGRESS:
			attempt_status = "In progress"
			action_label = "Continue Exam"
			action_url = reverse("examinations:attempt", args=(latest_attempt.pk,))
		elif latest_attempt.status in (ExamAttempt.Status.SUBMITTED, ExamAttempt.Status.AUTO_SUBMITTED):
			attempt_status = "Submitted"
			action_label = "View Result"
			action_url = reverse("examinations:result", args=(latest_attempt.pk,))
		else:
			attempt_status = "Not started"
			action_label = "Start Exam"
			action_url = reverse("examinations:instructions", args=(exam.pk,))
		is_exam_available = assignment.status in [ExamAssignment.Status.ACTIVE, ExamAssignment.Status.PENDING] and exam.is_available_now
		if latest_attempt and latest_attempt.status == ExamAttempt.Status.IN_PROGRESS:
			can_action = True
		else:
			can_action = is_exam_available and (latest_attempt is None or latest_attempt.status not in {ExamAttempt.Status.IN_PROGRESS})
		card = {
			"assignment": assignment,
			"exam": exam,
			"assignment_status": assignment.get_status_display(),
			"attempt_status": attempt_status,
			"can_action": can_action,
			"action_label": action_label,
			"action_url": action_url,
			"result_url": reverse("examinations:result", args=(latest_attempt.pk,)) if latest_attempt and latest_attempt.status in (ExamAttempt.Status.SUBMITTED, ExamAttempt.Status.AUTO_SUBMITTED) else None,
			"start_url": reverse("examinations:instructions", args=(exam.pk,)) if latest_attempt is None and is_exam_available else None,
		}
		if latest_attempt and latest_attempt.status in (ExamAttempt.Status.SUBMITTED, ExamAttempt.Status.AUTO_SUBMITTED):
			card["status_label"] = "Completed"
			my_examinations["completed"].append(card)
		elif latest_attempt and latest_attempt.status == ExamAttempt.Status.IN_PROGRESS:
			card["status_label"] = "In progress"
			if exam.start_time and timezone.now() < exam.start_time:
				my_examinations["upcoming"].append(card)
			else:
				my_examinations["available"].append(card)
		elif exam.start_time and timezone.now() < exam.start_time:
			card["status_label"] = "Upcoming"
			my_examinations["upcoming"].append(card)
		elif assignment.status in [ExamAssignment.Status.ACTIVE, ExamAssignment.Status.PENDING]:
			card["status_label"] = "Available"
			my_examinations["available"].append(card)
		else:
			card["status_label"] = "Completed"
			my_examinations["completed"].append(card)
	return {
		"stats": [
			{"label": "Published Courses", "value": published_courses.count(), "icon": "bi-collection", "note": "Available to explore."},
			{"label": "Total Enrolled Courses", "value": enrollments.count(), "icon": "bi-journal-check"},
			{"label": "Courses In Progress", "value": enrollments.filter(status=Enrollment.Status.ACTIVE).count(), "icon": "bi-hourglass-split"},
			{"label": "Completed Courses", "value": enrollments.filter(status=Enrollment.Status.COMPLETED).count(), "icon": "bi-check2-circle"},
			{"label": "Overall Learning Progress", "value": f"{overall_progress}%", "icon": "bi-graph-up-arrow"},
			{"label": "Average Quiz Percentage", "value": average_quiz_percentage, "icon": "bi-bar-chart-line"},
			{"label": "Total Quiz Attempts", "value": quiz_stats["total"], "icon": "bi-patch-question"},
			{"label": "Best Quiz Score", "value": best_quiz_percentage, "icon": "bi-trophy"},
		],
		"courses": enrollments.order_by("-enrolled_at", "-pk")[:6],
		"explore_courses": published_courses.select_related(
			"subject", "teacher",
		).order_by("-created_at", "-pk")[:6],
		"recent_materials": recent_materials,
		"recent_conversations": ChatConversation.objects.filter(
			user=user,
		).order_by("-updated_at", "-pk")[:5],
		"recent_generated_notes": AIGeneratedNote.objects.filter(
			user=user,
		).select_related("study_material").order_by("-created_at", "-pk")[:3],
		"question_paper_count": QuestionPaper.objects.filter(student=user).count(),
		"recent_question_answers": GeneratedAnswer.objects.filter(
			student=user,
		).select_related("question", "question__question_paper").order_by(
			"-created_at", "-pk",
		)[:3],
		"recent_quiz_attempts": quiz_attempts.select_related(
			"quiz", "quiz__course",
		).order_by("-submitted_at", "-pk")[:3],
		"activities": [
			{"title": f"Completed {row['lesson_progress__lesson__title']}", "created_at": row["lesson_progress__updated_at"]}
			for row in recent_completions
		],
		"progress": [
			{"label": enrollment.course.title, "value": enrollment.progress_percentage}
			for enrollment in enrollments.order_by("-enrolled_at", "-pk")[:6]
		],
		"lesson_progress": [
			{"label": "Completed", "value": completed_lessons},
			{"label": "Remaining", "value": max(total_lessons - completed_lessons, 0)},
		] if total_lessons else [],
		"my_examinations": my_examinations,
	}


def _safe_percentage(numerator, denominator):
	if denominator in (None, 0):
		return 0
	return round(float(numerator) * 100 / float(denominator), 2)


def get_student_analytics_data(user):
	enrollments = with_progress(Enrollment.objects.filter(student=user).exclude(status=Enrollment.Status.CANCELLED).select_related("course", "course__subject"))
	course_count = enrollments.count()
	completed_courses = enrollments.filter(status=Enrollment.Status.COMPLETED).count()
	in_progress_courses = enrollments.filter(status=Enrollment.Status.ACTIVE).count()
	overall_course_completion = 0
	if course_count:
		overall_course_completion = round(sum(float(row.progress_percentage or 0) for row in enrollments) / course_count, 2)

	quiz_attempts = AIQuizAttempt.objects.filter(student=user).select_related("quiz", "quiz__course", "quiz__study_material")
	quiz_total = quiz_attempts.count()
	quiz_average = quiz_attempts.aggregate(avg=Avg("percentage"))['avg']
	quiz_highest = quiz_attempts.aggregate(highest=Max("percentage"))['highest']
	quiz_lowest = quiz_attempts.aggregate(lowest=Min("percentage"))['lowest']

	exam_attempts = ExamAttempt.objects.filter(student=user, status__in=[ExamAttempt.Status.SUBMITTED, ExamAttempt.Status.AUTO_SUBMITTED]).select_related("examination", "examination__course")
	exam_total = exam_attempts.count()
	exam_average = exam_attempts.aggregate(avg=Avg("percentage"))['avg']
	exam_passed = exam_attempts.filter(passed=True).count()
	exam_failed = exam_attempts.filter(passed=False).count()
	exam_highest = exam_attempts.aggregate(highest=Max("percentage"))['highest']
	course_completion_labels = [
		{"label": row.course.title, "value": float(row.progress_percentage or 0)}
		for row in enrollments.order_by("-enrolled_at", "-pk")[:8]
	]
	course_completion_chart = [
		{"label": "Completed", "value": completed_courses},
		{"label": "In progress", "value": in_progress_courses},
	]
	quiz_chart = [
		{"label": row.quiz.title, "value": float(row.percentage or 0)}
		for row in quiz_attempts.order_by("-submitted_at", "-pk")[:8]
	]
	exam_chart = [
		{"label": row.examination.title, "value": float(row.percentage or 0)}
		for row in exam_attempts.order_by("-submitted_at", "-pk")[:8]
	]
	progress_over_time = {}
	for enrollment in enrollments.order_by("enrolled_at"):
		month = enrollment.enrolled_at.strftime("%Y-%m")
		progress_over_time.setdefault(month, []).append(float(enrollment.progress_percentage or 0))
	learning_progress_chart = [
		{"label": month, "value": round(sum(values) / len(values), 2)}
		for month, values in sorted(progress_over_time.items())
	]
	subject_performance = (
		ExamAttempt.objects.filter(student=user, status__in=[ExamAttempt.Status.SUBMITTED, ExamAttempt.Status.AUTO_SUBMITTED])
		.values("examination__subject__name")
		.annotate(avg_score=Avg("percentage"), attempts=Count("pk"))
		.order_by("-avg_score")
	)
	subject_chart = [
		{"label": row["examination__subject__name"] or "Unspecified", "value": float(row["avg_score"] or 0)}
		for row in subject_performance[:6]
	]

	recent_activity = []
	for attempt in quiz_attempts.order_by("-submitted_at", "-pk")[:5]:
		recent_activity.append({
			"type": "AI Quiz",
			"title": attempt.quiz.title,
			"date": attempt.submitted_at,
			"value": f"{attempt.score}/{attempt.total_questions}",
		})
	for attempt in exam_attempts.order_by("-submitted_at", "-pk")[:5]:
		recent_activity.append({
			"type": "Examination",
			"title": attempt.examination.title,
			"date": attempt.submitted_at,
			"value": f"{attempt.score}/{attempt.examination.total_marks or 0}",
		})
	recent_activity = sorted(recent_activity, key=lambda item: item["date"], reverse=True)[:8]

	return {
		"stats": [
			{"label": "Enrolled Courses", "value": course_count, "icon": "bi-journal-check"},
			{"label": "Courses Completed", "value": completed_courses, "icon": "bi-check2-circle"},
			{"label": "Courses in Progress", "value": in_progress_courses, "icon": "bi-hourglass-split"},
			{"label": "Overall Completion", "value": f"{overall_course_completion}%", "icon": "bi-graph-up-arrow"},
			{"label": "AI Quizzes Attempted", "value": quiz_total, "icon": "bi-lightning-charge"},
			{"label": "AI Quiz Avg", "value": f"{quiz_average:.1f}%" if quiz_average is not None else "0.0%", "icon": "bi-bar-chart-line"},
			{"label": "Highest Quiz Score", "value": f"{quiz_highest:.1f}%" if quiz_highest is not None else "0.0%", "icon": "bi-trophy"},
			{"label": "Formal Exams Attempted", "value": exam_total, "icon": "bi-pencil-square"},
			{"label": "Exam Avg Score", "value": f"{exam_average:.1f}%" if exam_average is not None else "0.0%", "icon": "bi-clipboard-data"},
			{"label": "Exams Passed", "value": exam_passed, "icon": "bi-check-circle"},
			{"label": "Exams Failed", "value": exam_failed, "icon": "bi-x-circle"},
		],
		"course_completion_chart": course_completion_chart,
		"quiz_chart": quiz_chart,
		"exam_chart": exam_chart,
		"learning_progress_chart": learning_progress_chart,
		"subject_chart": subject_chart,
		"recent_activity": recent_activity,
		"quiz_history": list(quiz_attempts.order_by("-submitted_at", "-pk")[:10].values("quiz__title", "submitted_at", "score", "percentage", "total_questions")),
		"exam_history": list(exam_attempts.order_by("-submitted_at", "-pk")[:10].values("examination__title", "examination__course__title", "submitted_at", "score", "percentage", "passed", "examination__total_marks")),
		"chart_panels": [
			{"id": "student-course-completion", "data_id": "student-course-completion-data", "title": "Course completion", "type": "doughnut", "data": course_completion_chart},
			{"id": "student-ai-quizzes", "data_id": "student-ai-quizzes-data", "title": "AI quiz performance", "type": "bar", "data": quiz_chart},
			{"id": "student-exams", "data_id": "student-exams-data", "title": "Formal examination scores", "type": "bar", "data": exam_chart},
			{"id": "student-learning-trend", "data_id": "student-learning-trend-data", "title": "Learning progress over time", "type": "line", "data": learning_progress_chart},
			{"id": "student-subjects", "data_id": "student-subjects-data", "title": "Subject-wise performance", "type": "bar", "data": subject_chart},
		],
	}


def get_teacher_analytics_data(user):
	courses = Course.objects.filter(teacher=user).select_related("subject")
	teacher_course_ids = list(courses.values_list("pk", flat=True))
	student_enrollments = Enrollment.objects.filter(course__teacher=user).exclude(status=Enrollment.Status.CANCELLED)
	students_count = student_enrollments.values("student_id").distinct().count()
	published_exams = Examination.objects.filter(teacher=user, status=Examination.Status.PUBLISHED).count()
	ai_quizzes = AIQuiz.objects.filter(course__teacher=user).count()
	exam_attempts = ExamAttempt.objects.filter(examination__teacher=user, status__in=[ExamAttempt.Status.SUBMITTED, ExamAttempt.Status.AUTO_SUBMITTED])
	attempt_total = exam_attempts.count()
	avg_exam_score = exam_attempts.aggregate(avg=Avg("percentage"))['avg'] or 0
	pass_count = exam_attempts.filter(passed=True).count()
	fail_count = exam_attempts.filter(passed=False).count()
	course_enrollment_chart = list(
		student_enrollments.values("course__title")
		.annotate(total=Count("pk"))
		.order_by("-total")[:8]
	)
	course_completion_chart = []
	for course in courses.order_by("title")[:8]:
		course_rows = Enrollment.objects.filter(course=course).exclude(status=Enrollment.Status.CANCELLED)
		completed = course_rows.filter(status=Enrollment.Status.COMPLETED).count()
		active = course_rows.filter(status=Enrollment.Status.ACTIVE).count()
		course_completion_chart.append({"label": course.title, "value": completed + active})
	course_exam_perf = list(
		exam_attempts.values("examination__title")
		.annotate(avg_score=Avg("percentage"), attempts=Count("pk"))
		.order_by("-avg_score")[:8]
	)
	student_dist = [
		{"label": "Passing", "value": pass_count},
		{"label": "Failing", "value": fail_count},
	]
	activity_over_time = (
		Enrollment.objects.filter(course__teacher=user)
		.exclude(status=Enrollment.Status.CANCELLED)
		.annotate(month=Func("enrolled_at", function="DATE_FORMAT", template="%(function)s(%(expressions)s, '%%Y-%%m')", output_field=CharField()))
		.values("month")
		.annotate(total=Count("pk"))
		.order_by("month")
	)
	activity_data = [{"label": row["month"], "value": row["total"]} for row in activity_over_time[:12]]
	student_report = []
	for enrollment in Enrollment.objects.filter(course__teacher=user).exclude(status=Enrollment.Status.CANCELLED).select_related("student", "course"):
		quiz_avg = AIQuizAttempt.objects.filter(student=enrollment.student, quiz__course=enrollment.course).aggregate(avg=Avg("percentage"))['avg'] or 0
		exam_avg = ExamAttempt.objects.filter(student=enrollment.student, examination__course=enrollment.course, status__in=[ExamAttempt.Status.SUBMITTED, ExamAttempt.Status.AUTO_SUBMITTED]).aggregate(avg=Avg("percentage"))['avg'] or 0
		overall = round((float(quiz_avg) * 0.4) + (float(exam_avg) * 0.6), 2)
		student_report.append({
			"student": enrollment.student.get_full_name() or enrollment.student.username,
			"course": enrollment.course.title,
			"completion": getattr(enrollment, "progress_percentage", 0),
			"ai_quiz_average": quiz_avg,
			"formal_exam_average": exam_avg,
			"overall": overall,
			"status": "Pass" if overall >= 50 else "Needs attention",
		})
	return {
		"stats": [
			{"label": "Total Courses", "value": courses.count(), "icon": "bi-collection"},
			{"label": "Enrolled Students", "value": students_count, "icon": "bi-people"},
			{"label": "Published Examinations", "value": published_exams, "icon": "bi-pencil-square"},
			{"label": "AI Practice Quizzes", "value": ai_quizzes, "icon": "bi-lightning-charge"},
			{"label": "Examination Attempts", "value": attempt_total, "icon": "bi-clipboard-check"},
			{"label": "Average Performance", "value": f"{avg_exam_score:.1f}%" if avg_exam_score is not None else "0.0%", "icon": "bi-graph-up-arrow"},
		],
		"course_enrollment_chart": [{"label": row["course__title"], "value": row["total"]} for row in course_enrollment_chart],
		"course_completion_chart": course_completion_chart,
		"exam_performance_chart": [{"label": row["examination__title"], "value": float(row["avg_score"] or 0)} for row in course_exam_perf],
		"student_distribution_chart": student_dist,
		"activity_over_time": activity_data,
		"student_report": student_report,
		"chart_panels": [
			{"id": "teacher-course-enrollment", "data_id": "teacher-course-enrollment-data", "title": "Course-wise student enrollment", "type": "bar", "data": [{"label": row["course__title"], "value": row["total"]} for row in course_enrollment_chart]},
			{"id": "teacher-course-completion", "data_id": "teacher-course-completion-data", "title": "Course completion rates", "type": "doughnut", "data": course_completion_chart},
			{"id": "teacher-exam-performance", "data_id": "teacher-exam-performance-data", "title": "Examination performance", "type": "bar", "data": [{"label": row["examination__title"], "value": float(row["avg_score"] or 0)} for row in course_exam_perf]},
			{"id": "teacher-student-distribution", "data_id": "teacher-student-distribution-data", "title": "Student performance distribution", "type": "doughnut", "data": student_dist},
			{"id": "teacher-activity-over-time", "data_id": "teacher-activity-over-time-data", "title": "Course activity over time", "type": "line", "data": activity_data},
		],
	}


def get_admin_analytics_data():
	students = User.objects.filter(role=User.Role.STUDENT).count()
	teachers = User.objects.filter(role=User.Role.TEACHER).count()
	pending_teachers = User.objects.filter(role=User.Role.TEACHER, teacher_status=User.TeacherStatus.PENDING).count()
	courses = Course.objects.count()
	enrollments = Enrollment.objects.exclude(status=Enrollment.Status.CANCELLED).count()
	materials = StudyMaterial.objects.count()
	ai_quizzes = AIQuiz.objects.count()
	exams_total = Examination.objects.count()
	exam_attempts = ExamAttempt.objects.filter(status__in=[ExamAttempt.Status.SUBMITTED, ExamAttempt.Status.AUTO_SUBMITTED]).count()
	completed_courses = Enrollment.objects.filter(status=Enrollment.Status.COMPLETED).count()
	platform_average = ExamAttempt.objects.filter(status__in=[ExamAttempt.Status.SUBMITTED, ExamAttempt.Status.AUTO_SUBMITTED]).aggregate(avg=Avg("percentage"))['avg'] or 0
	reg_rows = (
		User.objects.annotate(month=Func("date_joined", function="DATE_FORMAT", template="%(function)s(%(expressions)s, '%%Y-%%m')", output_field=CharField()))
		.values("month")
		.annotate(total=Count("pk"))
		.order_by("month")
	)
	monthly_data = [{"label": row["month"], "value": row["total"]} for row in reg_rows[:12]]
	course_enrollment = list(
		Enrollment.objects.exclude(status=Enrollment.Status.CANCELLED)
		.values("course__title")
		.annotate(total=Count("pk"))
		.order_by("-total")[:8]
	)
	category_distribution = list(
		Course.objects.values("category__name")
		.annotate(total=Count("pk"))
		.order_by("-total")[:8]
	)
	ai_quiz_activity = list(
		AIQuizAttempt.objects.values("quiz__title")
		.annotate(total=Count("pk"))
		.order_by("-total")[:8]
	)
	exam_pass_fail = [
		{"label": "Passed", "value": ExamAttempt.objects.filter(status__in=[ExamAttempt.Status.SUBMITTED, ExamAttempt.Status.AUTO_SUBMITTED], passed=True).count()},
		{"label": "Failed", "value": ExamAttempt.objects.filter(status__in=[ExamAttempt.Status.SUBMITTED, ExamAttempt.Status.AUTO_SUBMITTED], passed=False).count()},
	]
	return {
		"stats": [
			{"label": "Registered Students", "value": students, "icon": "bi-mortarboard"},
			{"label": "Registered Teachers", "value": teachers, "icon": "bi-people"},
			{"label": "Pending Teacher Approvals", "value": pending_teachers, "icon": "bi-person-check"},
			{"label": "Total Courses", "value": courses, "icon": "bi-collection"},
			{"label": "Total Enrollments", "value": enrollments, "icon": "bi-journal-check"},
			{"label": "Study Materials", "value": materials, "icon": "bi-file-earmark-text"},
			{"label": "AI Quizzes", "value": ai_quizzes, "icon": "bi-lightning-charge"},
			{"label": "Formal Examinations", "value": exams_total, "icon": "bi-pencil-square"},
			{"label": "Examination Attempts", "value": exam_attempts, "icon": "bi-clipboard-check"},
			{"label": "Completed Courses", "value": completed_courses, "icon": "bi-check2-circle"},
			{"label": "Platform Avg Performance", "value": f"{platform_average:.1f}%" if platform_average is not None else "0.0%", "icon": "bi-graph-up-arrow"},
		],
		"chart_panels": [
			{"id": "admin-registration", "data_id": "admin-registration-data", "title": "Student and teacher registration statistics", "type": "line", "data": monthly_data},
			{"id": "admin-enrollment-trend", "data_id": "admin-enrollment-trend-data", "title": "Course enrollment statistics", "type": "bar", "data": [{"label": row["course__title"], "value": row["total"]} for row in course_enrollment]},
			{"id": "admin-category", "data_id": "admin-category-data", "title": "Course category distribution", "type": "doughnut", "data": [{"label": row["category__name"], "value": row["total"]} for row in category_distribution]},
			{"id": "admin-ai-quiz", "data_id": "admin-ai-quiz-data", "title": "AI quiz activity", "type": "bar", "data": [{"label": row["quiz__title"], "value": row["total"]} for row in ai_quiz_activity]},
			{"id": "admin-exam-passfail", "data_id": "admin-exam-passfail-data", "title": "Formal examination pass/fail statistics", "type": "doughnut", "data": exam_pass_fail},
			{"id": "admin-platform-activity", "data_id": "admin-platform-activity-data", "title": "Monthly platform activity", "type": "line", "data": monthly_data},
		],
	}


def get_teacher_dashboard_data(user):
	courses = Course.objects.filter(teacher=user).select_related("category", "subject")
	counts = courses.aggregate(
		total=Count("pk"),
		published=Count("pk", filter=Q(status=Course.Status.PUBLISHED)),
		draft=Count("pk", filter=Q(status=Course.Status.DRAFT)),
		archived=Count("pk", filter=Q(status=Course.Status.ARCHIVED)),
	)
	materials = StudyMaterial.objects.filter(course__teacher=user)
	material_counts = materials.aggregate(
		total=Count("pk"),
		pdfs=Count("pk", filter=Q(material_type=StudyMaterial.MaterialType.PDF)),
		videos=Count("pk", filter=Q(material_type=StudyMaterial.MaterialType.VIDEO)),
		published=Count("pk", filter=Q(status=StudyMaterial.Status.PUBLISHED)),
		draft=Count("pk", filter=Q(status=StudyMaterial.Status.DRAFT)),
	)
	teacher_course_ids = Course.objects.filter(teacher=user).values_list("pk", flat=True)
	teacher_enrollments = Enrollment.objects.filter(
		course_id__in=teacher_course_ids,
	).exclude(status=Enrollment.Status.CANCELLED)
	enrollment_counts = teacher_enrollments.aggregate(
		active=Count("pk", filter=Q(status=Enrollment.Status.ACTIVE)),
		completed=Count("pk", filter=Q(status=Enrollment.Status.COMPLETED)),
	)
	enrollment_students = teacher_enrollments.values("student_id").distinct().count()
	exam_counts = Examination.objects.filter(teacher=user).aggregate(
		total=Count("pk"),
		published=Count("pk", filter=Q(status=Examination.Status.PUBLISHED)),
		draft=Count("pk", filter=Q(status=Examination.Status.DRAFT)),
	)
	assigned_students = ExamAssignment.objects.filter(exam__teacher=user).values("student_id").distinct().count()
	submitted_attempts = ExamAttempt.objects.filter(
		examination__teacher=user,
		status__in=[ExamAttempt.Status.SUBMITTED, ExamAttempt.Status.AUTO_SUBMITTED],
	).count()
	course_reports = list(courses.annotate(
		enrollment_count=Count(
			"enrollments",
			filter=~Q(enrollments__status=Enrollment.Status.CANCELLED),
			distinct=True,
		),
		completed_count=Count(
			"enrollments",
			filter=Q(enrollments__status=Enrollment.Status.COMPLETED),
			distinct=True,
		),
	).order_by("title").values("pk", "slug", "title", "enrollment_count", "completed_count"))
	return {
		"stats": [
			{"label": "Total Courses", "value": counts["total"], "icon": "bi-collection"},
			{"label": "Published Courses", "value": counts["published"], "icon": "bi-globe2"},
			{"label": "Draft Courses", "value": counts["draft"], "icon": "bi-file-earmark"},
			{"label": "Archived Courses", "value": counts["archived"], "icon": "bi-archive"},
			{"label": "Total Enrolled Students", "value": enrollment_students, "icon": "bi-people"},
			{"label": "Active Enrollments", "value": enrollment_counts["active"], "icon": "bi-person-check"},
			{"label": "Completed Enrollments", "value": enrollment_counts["completed"], "icon": "bi-mortarboard"},
			{"label": "Total Uploaded Materials", "value": material_counts["total"], "icon": "bi-folder2-open"},
			{"label": "PDFs", "value": material_counts["pdfs"], "icon": "bi-file-earmark-pdf"},
			{"label": "Videos", "value": material_counts["videos"], "icon": "bi-camera-video"},
			{"label": "Published Materials", "value": material_counts["published"], "icon": "bi-globe2"},
			{"label": "Draft Materials", "value": material_counts["draft"], "icon": "bi-file-earmark"},
			{"label": "Examinations Created", "value": exam_counts["total"], "icon": "bi-pencil-square"},
			{"label": "Published Examinations", "value": exam_counts["published"], "icon": "bi-check2-circle"},
			{"label": "Draft Examinations", "value": exam_counts["draft"], "icon": "bi-file-earmark-text"},
			{"label": "Assigned Students", "value": assigned_students, "icon": "bi-people-fill"},
			{"label": "Submitted Attempts", "value": submitted_attempts, "icon": "bi-clipboard-check"},
		],
		"courses": courses.order_by("-created_at", "-pk")[:8],
		"recent_materials": materials.order_by("-created_at", "-pk")[:5],
		"enrollments": [
			{"label": row["title"], "value": row["enrollment_count"]}
			for row in course_reports if row["enrollment_count"]
		],
		"completion_overview": [
			{"label": row["title"], "value": row["completed_count"]}
			for row in course_reports if row["enrollment_count"]
		],
		"course_reports": course_reports,
		"exams": Examination.objects.filter(teacher=user).select_related("course", "teacher").order_by("-created_at", "-pk")[:10],
		"activities": [],
	}


def get_admin_dashboard_data(page_number=None, enrollment_page=None, enrollment_status="", course_filter=""):
	counts = User.objects.aggregate(
		total_users=Count("pk"),
		students=Count("pk", filter=Q(role=User.Role.STUDENT)),
		teachers=Count("pk", filter=Q(role=User.Role.TEACHER)),
		approved_teachers=Count(
			"pk",
			filter=Q(role=User.Role.TEACHER, teacher_status=User.TeacherStatus.APPROVED),
		),
		pending_teachers=Count(
			"pk",
			filter=Q(role=User.Role.TEACHER, teacher_status=User.TeacherStatus.PENDING),
		),
	)
	course_counts = Course.objects.aggregate(
		total=Count("pk"),
		published=Count("pk", filter=Q(status=Course.Status.PUBLISHED)),
		draft=Count("pk", filter=Q(status=Course.Status.DRAFT)),
		archived=Count("pk", filter=Q(status=Course.Status.ARCHIVED)),
	)
	material_counts = StudyMaterial.objects.aggregate(
		total=Count("pk"),
		pdfs=Count("pk", filter=Q(material_type=StudyMaterial.MaterialType.PDF)),
		videos=Count("pk", filter=Q(material_type=StudyMaterial.MaterialType.VIDEO)),
	)
	enrollment_counts = Enrollment.objects.aggregate(
		total=Count("pk"),
		active=Count("pk", filter=Q(status=Enrollment.Status.ACTIVE)),
		completed=Count("pk", filter=Q(status=Enrollment.Status.COMPLETED)),
		cancelled=Count("pk", filter=Q(status=Enrollment.Status.CANCELLED)),
	)

	enrollment_queryset = with_progress(Enrollment.objects.select_related(
		"student", "course", "course__teacher", "course__subject",
	).order_by("-enrolled_at", "-pk"))
	if enrollment_status in Enrollment.Status.values:
		enrollment_queryset = enrollment_queryset.filter(status=enrollment_status)
	else:
		enrollment_status = ""
	if course_filter.isdigit():
		enrollment_queryset = enrollment_queryset.filter(course_id=course_filter)
	else:
		course_filter = ""
	enrollment_page_obj = Paginator(enrollment_queryset, 20).get_page(enrollment_page)
	enrollment_course_rows = Course.objects.annotate(
		enrollment_count=Count(
			"enrollments",
			filter=~Q(enrollments__status=Enrollment.Status.CANCELLED),
			distinct=True,
		),
		completed_count=Count(
			"enrollments",
			filter=Q(enrollments__status=Enrollment.Status.COMPLETED),
			distinct=True,
		),
	).filter(enrollment_count__gt=0).order_by("title").values(
		"title", "enrollment_count", "completed_count",
	)

	user_queryset = User.objects.order_by("-date_joined", "-pk")
	recent_users = Paginator(user_queryset, 10).get_page(page_number)
	pending_teachers = User.objects.filter(
		role=User.Role.TEACHER,
		teacher_status=User.TeacherStatus.PENDING,
	).order_by("date_joined", "pk")[:10]

	registration_rows = (
		User.objects.filter(date_joined__gte=timezone.now() - timedelta(days=365))
		.annotate(month=Func(
			"date_joined",
			function="DATE_FORMAT",
			template="%(function)s(%(expressions)s, '%%%%Y-%%%%m')",
			output_field=CharField(),
		))
		.values("month")
		.annotate(total=Count("pk"))
		.order_by("month")
	)
	monthly_registrations = [
		{"label": datetime.strptime(row["month"], "%Y-%m").strftime("%b %Y"), "value": row["total"]}
		for row in registration_rows
	]

	teacher_status_rows = (
		User.objects.filter(role=User.Role.TEACHER)
		.values("teacher_status")
		.annotate(total=Count("pk"))
		.order_by("teacher_status")
	)
	teacher_status_chart = [
		{
			"label": User.TeacherStatus(row["teacher_status"]).label,
			"value": row["total"],
		}
		for row in teacher_status_rows
	]

	return {
		"stats": [
			{"label": "Registered Users", "value": counts["total_users"], "icon": "bi-people"},
			{"label": "Students", "value": counts["students"], "icon": "bi-mortarboard"},
			{"label": "Teachers", "value": counts["teachers"], "icon": "bi-person-workspace"},
			{"label": "Approved Teachers", "value": counts["approved_teachers"], "icon": "bi-person-check"},
			{"label": "Pending Approvals", "value": counts["pending_teachers"], "icon": "bi-hourglass-split"},
			{"label": "Total Courses", "value": course_counts["total"], "icon": "bi-collection"},
			{"label": "Published Courses", "value": course_counts["published"], "icon": "bi-globe2"},
			{"label": "Draft Courses", "value": course_counts["draft"], "icon": "bi-file-earmark"},
			{"label": "Archived Courses", "value": course_counts["archived"], "icon": "bi-archive"},
			{"label": "Total Study Materials", "value": material_counts["total"], "icon": "bi-folder2-open"},
			{"label": "PDF Materials", "value": material_counts["pdfs"], "icon": "bi-file-earmark-pdf"},
			{"label": "Video Lectures", "value": material_counts["videos"], "icon": "bi-camera-video"},
			{"label": "Total Course Enrollments", "value": enrollment_counts["total"], "icon": "bi-person-plus"},
			{"label": "Active Enrollments", "value": enrollment_counts["active"], "icon": "bi-person-check"},
			{"label": "Completed Enrollments", "value": enrollment_counts["completed"], "icon": "bi-mortarboard"},
		],
		"recent_users": recent_users,
		"recent_materials": StudyMaterial.objects.select_related(
			"course", "subject", "uploaded_by",
		).order_by("-created_at", "-pk")[:8],
		"pending_teachers": pending_teachers,
		"role_chart": [
			{"label": "Students", "value": counts["students"]},
			{"label": "Teachers", "value": counts["teachers"]},
			{"label": "Admin role", "value": User.objects.filter(role=User.Role.ADMIN).count()},
		] if counts["total_users"] else [],
		"monthly_registrations": monthly_registrations,
		"teacher_status_chart": teacher_status_chart,
		"enrollment_status_chart": [
			{"label": label, "value": enrollment_counts[key]}
			for key, label in (
				("active", "Active"),
				("completed", "Completed"),
				("cancelled", "Cancelled"),
			)
		] if enrollment_counts["total"] else [],
		"course_completion_chart": [
			{"label": row["title"], "value": row["completed_count"]}
			for row in enrollment_course_rows
		],
		"enrollments": enrollment_page_obj,
		"enrollment_status_filter": enrollment_status,
		"course_filter": course_filter,
		"enrollment_courses": Course.objects.order_by("title"),
		"enrollment_status_choices": Enrollment.Status.choices,
	}