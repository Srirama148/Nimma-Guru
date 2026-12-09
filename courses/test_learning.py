from tempfile import TemporaryDirectory

import pymupdf
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from accounts.models import User
from dashboard.services import (
    get_admin_dashboard_data,
    get_student_dashboard_data,
    get_teacher_dashboard_data,
)
from materials.models import StudyMaterial

from .models import Course, CourseCategory, Enrollment, LessonProgress, Subject


PASSWORD = "K9!nD4#sP8@wR"


class CourseLearningTests(TestCase):
	def setUp(self):
		self.private_storage = TemporaryDirectory()
		self.storage_settings = override_settings(PRIVATE_MEDIA_ROOT=self.private_storage.name)
		self.storage_settings.enable()
		self.addCleanup(self.storage_settings.disable)
		self.addCleanup(self.private_storage.cleanup)
		self.teacher = User.objects.create_user(
			username="learning_teacher", email="learning-teacher@example.test", password=PASSWORD,
			role=User.Role.TEACHER, teacher_status=User.TeacherStatus.APPROVED,
		)
		self.other_teacher = User.objects.create_user(
			username="learning_other_teacher", email="learning-other@example.test", password=PASSWORD,
			role=User.Role.TEACHER, teacher_status=User.TeacherStatus.APPROVED,
		)
		self.pending_teacher = User.objects.create_user(
			username="learning_pending_teacher", email="learning-pending@example.test", password=PASSWORD,
			role=User.Role.TEACHER, teacher_status=User.TeacherStatus.PENDING,
		)
		self.student = User.objects.create_user(
			username="learning_student", email="learning-student@example.test", password=PASSWORD,
			role=User.Role.STUDENT,
		)
		self.other_student = User.objects.create_user(
			username="learning_other_student", email="learning-other-student@example.test", password=PASSWORD,
			role=User.Role.STUDENT,
		)
		self.admin = User.objects.create_superuser(
			username="learning_admin", email="learning-admin@example.test", password=PASSWORD,
		)
		self.category = CourseCategory.objects.create(name="Learning Category")
		self.subject = Subject.objects.create(
			name="Learning Subject", subject_code="LRN101", department="CSE", semester=1,
		)
		self.course = self.make_course(self.teacher, "Published Learning Course")
		self.other_course = self.make_course(self.other_teacher, "Other Learning Course")

	def make_course(self, teacher=None, title="Learning Course", status=Course.Status.PUBLISHED):
		return Course.objects.create(
			title=title,
			description="A course for testing learning progress.",
			category=self.category,
			subject=self.subject,
			teacher=teacher or self.teacher,
			difficulty_level=Course.DifficultyLevel.BEGINNER,
			duration="4 weeks",
			status=status,
		)

	def make_lesson(self, course=None, title="Lesson", order=0, status=StudyMaterial.Status.PUBLISHED):
		course = course or self.course
		lesson = StudyMaterial(
			title=title,
			description=f"Details for {title}.",
			course=course,
			subject=course.subject,
			semester=course.subject.semester,
			uploaded_by=course.teacher,
			material_type=StudyMaterial.MaterialType.VIDEO,
			video_url="https://youtu.be/dQw4w9WgXcQ",
			order=order,
			status=status,
		)
		lesson.save()
		return lesson

	def enroll(self, student=None, course=None):
		return Enrollment.objects.create(
			student=student or self.student,
			course=course or self.course,
		)

	def test_student_can_enroll_and_repeated_post_is_idempotent(self):
		self.client.force_login(self.student)
		url = reverse("courses:enroll", args=(self.course.slug,))
		response = self.client.post(url, {"student": self.other_student.pk})
		self.assertRedirects(response, reverse("courses:learn", args=(self.course.slug,)))
		self.assertTrue(Enrollment.objects.filter(student=self.student, course=self.course).exists())
		self.assertFalse(Enrollment.objects.filter(student=self.other_student, course=self.course).exists())
		self.client.post(url)
		self.assertEqual(Enrollment.objects.filter(student=self.student, course=self.course).count(), 1)

	def test_enrollment_requires_student_role_login_and_post(self):
		url = reverse("courses:enroll", args=(self.course.slug,))
		self.assertEqual(self.client.get(url).status_code, 405)
		self.assertEqual(self.client.post(url).status_code, 302)
		for user in (self.teacher, self.pending_teacher):
			self.client.force_login(user)
			self.assertEqual(self.client.post(url).status_code, 403)
		self.assertEqual(Enrollment.objects.count(), 0)

	def test_enrollment_and_lesson_completion_require_csrf(self):
		csrf_client = Client(enforce_csrf_checks=True)
		csrf_client.force_login(self.student)
		enroll_url = reverse("courses:enroll", args=(self.course.slug,))
		self.assertEqual(csrf_client.post(enroll_url).status_code, 403)
		lesson = self.make_lesson()
		enrollment = self.enroll()
		self.assertEqual(csrf_client.post(reverse("lesson_complete", args=(lesson.pk,))).status_code, 403)
		self.assertFalse(LessonProgress.objects.filter(enrollment=enrollment).exists())

	def test_enrollment_rejects_draft_and_archived_courses(self):
		self.client.force_login(self.student)
		for status in (Course.Status.DRAFT, Course.Status.ARCHIVED):
			course = self.make_course(title=f"{status.title()} Course", status=status)
			self.assertEqual(self.client.post(reverse("courses:enroll", args=(course.slug,))).status_code, 403)
		self.assertEqual(Enrollment.objects.count(), 0)

	def test_enrollment_model_rejects_nonstudent_and_duplicate_records(self):
		with self.assertRaises(ValidationError):
			Enrollment.objects.create(student=self.teacher, course=self.course)
		self.enroll()
		with self.assertRaises(ValidationError):
			Enrollment.objects.create(student=self.student, course=self.course)

	def test_my_courses_is_private_and_filters_by_status(self):
		active = self.enroll()
		completed_lesson = self.make_lesson(course=self.other_course)
		completed = self.enroll(student=self.other_student, course=self.other_course)
		LessonProgress.objects.create(enrollment=completed, lesson=completed_lesson, is_completed=True)
		self.client.force_login(self.student)
		url = reverse("my_courses")
		all_courses = self.client.get(url)
		self.assertContains(all_courses, self.course.title)
		self.assertNotContains(all_courses, self.other_course.title)
		self.assertContains(self.client.get(url, {"status": "active"}), self.course.title)
		self.assertNotContains(self.client.get(url, {"status": "completed"}), self.course.title)
		self.assertEqual(self.client.get(url, {"status": "active"}).context["enrollments"].count(), 1)
		self.assertEqual(active.status, Enrollment.Status.ACTIVE)

	def test_learning_pages_require_enrollment_and_hide_unpublished_lessons(self):
		published = self.make_lesson(title="Published lesson")
		draft = self.make_lesson(title="Draft lesson", order=1, status=StudyMaterial.Status.DRAFT)
		self.client.force_login(self.student)
		learn_url = reverse("courses:learn", args=(self.course.slug,))
		self.assertEqual(self.client.get(learn_url).status_code, 404)
		self.enroll()
		response = self.client.get(learn_url)
		self.assertContains(response, published.title)
		self.assertNotContains(response, draft.title)
		self.assertEqual(self.client.get(reverse("courses:lesson", args=(self.course.slug, draft.pk))).status_code, 403)
		self.client.logout()
		self.assertEqual(self.client.get(learn_url).status_code, 302)

	def test_owner_and_admin_can_preview_but_other_teacher_cannot(self):
		lesson = self.make_lesson()
		self.client.force_login(self.teacher)
		self.assertContains(self.client.get(reverse("courses:preview", args=(self.course.slug,))), lesson.title)
		self.client.force_login(self.other_teacher)
		self.assertEqual(self.client.get(reverse("courses:preview", args=(self.course.slug,))).status_code, 403)
		self.client.force_login(self.admin)
		self.assertEqual(self.client.get(reverse("courses:preview", args=(self.course.slug,))).status_code, 200)

	def test_completion_is_post_only_idempotent_and_records_timestamp(self):
		lesson = self.make_lesson()
		self.enroll()
		self.client.force_login(self.student)
		url = reverse("lesson_complete", args=(lesson.pk,))
		self.assertEqual(self.client.get(url).status_code, 405)
		self.client.post(url)
		progress = LessonProgress.objects.get(enrollment__student=self.student, lesson=lesson)
		completed_at = progress.completed_at
		self.client.post(url)
		progress.refresh_from_db()
		self.assertTrue(progress.is_completed)
		self.assertIsNotNone(progress.completed_at)
		self.assertEqual(progress.completed_at, completed_at)
		self.assertEqual(LessonProgress.objects.filter(enrollment__student=self.student, lesson=lesson).count(), 1)

	def test_completion_requires_enrollment_and_rejects_cross_course_lesson(self):
		lesson = self.make_lesson(course=self.other_course)
		self.enroll()
		self.client.force_login(self.student)
		self.assertEqual(self.client.post(reverse("lesson_complete", args=(lesson.pk,))).status_code, 404)
		self.assertFalse(LessonProgress.objects.exists())
		progress = LessonProgress(enrollment=Enrollment.objects.get(student=self.student), lesson=lesson)
		with self.assertRaises(ValidationError):
			progress.full_clean()

	def test_progress_percentage_uses_published_lessons_and_handles_zero(self):
		first = self.make_lesson(title="First")
		second = self.make_lesson(title="Second", order=1)
		self.make_lesson(title="Draft", order=2, status=StudyMaterial.Status.DRAFT)
		enrollment = self.enroll()
		self.client.force_login(self.student)
		self.client.post(reverse("lesson_complete", args=(first.pk,)))
		enrollment.refresh_from_db()
		self.assertEqual(enrollment.progress_percentage, 50)
		self.assertEqual(enrollment.total_lessons, 2)
		self.client.post(reverse("lesson_complete", args=(second.pk,)))
		enrollment.refresh_from_db()
		self.assertEqual(enrollment.progress_percentage, 100)
		zero_course = self.make_course(title="No Lessons")
		zero_enrollment = self.enroll(course=zero_course)
		self.assertEqual(zero_enrollment.progress_percentage, 0)
		self.assertEqual(zero_enrollment.status, Enrollment.Status.ACTIVE)

	def test_course_completion_reverses_when_new_published_lesson_is_added(self):
		first = self.make_lesson(title="First")
		enrollment = self.enroll()
		self.client.force_login(self.student)
		self.client.post(reverse("lesson_complete", args=(first.pk,)))
		enrollment.refresh_from_db()
		self.assertEqual(enrollment.status, Enrollment.Status.COMPLETED)
		self.assertIsNotNone(enrollment.completed_at)
		second = self.make_lesson(title="Second", order=1)
		enrollment.refresh_from_db()
		self.assertEqual(enrollment.status, Enrollment.Status.ACTIVE)
		self.assertIsNone(enrollment.completed_at)
		self.assertTrue(LessonProgress.objects.filter(enrollment=enrollment, lesson=first).exists())
		self.client.post(reverse("lesson_complete", args=(second.pk,)))
		enrollment.refresh_from_db()
		self.assertEqual(enrollment.status, Enrollment.Status.COMPLETED)

	def test_unpublishing_completed_lesson_recalculates_course_status(self):
		lesson = self.make_lesson()
		enrollment = self.enroll()
		self.client.force_login(self.student)
		self.client.post(reverse("lesson_complete", args=(lesson.pk,)))
		lesson.status = StudyMaterial.Status.DRAFT
		lesson.save(update_fields=("status", "updated_at"))
		enrollment.refresh_from_db()
		self.assertEqual(enrollment.progress_percentage, 0)
		self.assertEqual(enrollment.status, Enrollment.Status.ACTIVE)
		self.assertTrue(LessonProgress.objects.filter(enrollment=enrollment, lesson=lesson).exists())

	def test_deleting_lesson_preserves_history_and_recalculates_progress(self):
		lesson = self.make_lesson()
		enrollment = self.enroll()
		self.client.force_login(self.student)
		self.client.post(reverse("lesson_complete", args=(lesson.pk,)))
		enrollment.refresh_from_db()
		self.assertEqual(enrollment.status, Enrollment.Status.COMPLETED)
		lesson.delete()
		enrollment.refresh_from_db()
		progress = LessonProgress.objects.get(enrollment=enrollment)
		self.assertIsNone(progress.lesson_id)
		self.assertEqual(enrollment.status, Enrollment.Status.ACTIVE)
		self.assertEqual(enrollment.progress_percentage, 0)

	def test_student_dashboard_statistics_and_charts_use_real_progress(self):
		lesson = self.make_lesson()
		self.enroll()
		self.client.force_login(self.student)
		self.client.post(reverse("lesson_complete", args=(lesson.pk,)))
		data = get_student_dashboard_data(self.student)
		stats = {item["label"]: item["value"] for item in data["stats"]}
		self.assertEqual(stats["Total Enrolled Courses"], 1)
		self.assertEqual(stats["Courses In Progress"], 0)
		self.assertEqual(stats["Completed Courses"], 1)
		self.assertEqual(stats["Overall Learning Progress"], "100%")
		self.assertEqual(data["lesson_progress"][0]["value"], 1)
		response = self.client.get(reverse("student_dashboard"))
		self.assertContains(response, 'id="student-progress-data"')
		self.assertContains(response, 'id="student-lesson-data"')

	def test_teacher_dashboard_reports_only_owned_course_enrollments(self):
		self.enroll(student=self.student, course=self.course)
		self.enroll(student=self.other_student, course=self.other_course)
		data = get_teacher_dashboard_data(self.teacher)
		stats = {item["label"]: item["value"] for item in data["stats"]}
		self.assertEqual(stats["Total Enrolled Students"], 1)
		self.assertEqual(stats["Active Enrollments"], 1)
		self.assertEqual([item["label"] for item in data["enrollments"]], [self.course.title])
		self.client.force_login(self.teacher)
		self.assertEqual(self.client.get(reverse("courses:progress", args=(self.other_course.slug,))).status_code, 403)
		response = self.client.get(reverse("teacher_dashboard"))
		self.assertContains(response, 'id="teacher-enrollment-data"')

	def test_admin_dashboard_enrollment_statistics_filters_and_paginates(self):
		self.enroll()
		completed = self.enroll(student=self.other_student, course=self.other_course)
		completed_lesson = self.make_lesson(course=self.other_course)
		LessonProgress.objects.create(enrollment=completed, lesson=completed_lesson, is_completed=True)
		data = get_admin_dashboard_data()
		stats = {item["label"]: item["value"] for item in data["stats"]}
		self.assertEqual(stats["Total Course Enrollments"], 2)
		self.assertEqual(stats["Active Enrollments"], 1)
		self.assertEqual(stats["Completed Enrollments"], 1)
		self.assertEqual(sum(item["value"] for item in data["enrollment_status_chart"]), 2)
		self.assertEqual(get_admin_dashboard_data(enrollment_status="active")["enrollments"].paginator.count, 1)
		self.assertEqual(get_admin_dashboard_data(course_filter=str(self.course.pk))["enrollments"].paginator.count, 1)
		self.client.force_login(self.admin)
		response = self.client.get(reverse("admin_dashboard"))
		self.assertContains(response, 'id="admin-enrollment-chart-data"')
		self.assertContains(response, "Course Enrollments")

	def test_course_detail_has_student_enrollment_action(self):
		self.client.force_login(self.student)
		self.assertContains(self.client.get(reverse("courses:detail", args=(self.course.slug,))), "Enroll Now")
		self.enroll()
		self.assertContains(self.client.get(reverse("courses:detail", args=(self.course.slug,))), "Continue Learning")

	def test_teacher_cannot_delete_course_with_enrollment_history(self):
		self.enroll()
		self.client.force_login(self.teacher)
		response = self.client.post(reverse("courses:delete", args=(self.course.slug,)))
		self.assertRedirects(response, reverse("courses:teacher_courses"))
		self.assertTrue(Course.objects.filter(pk=self.course.pk).exists())

	def test_learning_pages_reuse_authenticated_phase_six_material_stream(self):
		lesson = self.make_lesson()
		document = pymupdf.open()
		document.new_page()
		lesson.pdf_file = SimpleUploadedFile("companion.pdf", document.tobytes(), content_type="application/pdf")
		lesson.save()
		self.enroll()
		self.client.force_login(self.student)
		learning = self.client.get(reverse("courses:lesson", args=(self.course.slug, lesson.pk)))
		self.assertContains(learning, reverse("materials:stream", args=(lesson.pk,)))
		stream = self.client.get(reverse("materials:stream", args=(lesson.pk,)))
		self.assertEqual(stream.status_code, 404)
		self.assertEqual(self.client.get(reverse("courses:progress", args=(self.course.slug,))).status_code, 200)
