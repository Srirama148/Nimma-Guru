from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from courses.models import Course, CourseCategory, Enrollment, Subject
from dashboard.services import get_admin_dashboard_data
from examinations.models import ExamAssignment, ExamAttempt, Examination


User = get_user_model()
TEST_PASSWORD = "K9!nD4#sP8@wR"


class DashboardAccessTests(TestCase):
	def setUp(self):
		self.student = User.objects.create_user(
			username="dashboard_student",
			email="dashboard-student@example.test",
			password=TEST_PASSWORD,
			first_name="Student",
			role=User.Role.STUDENT,
		)
		self.approved_teacher = User.objects.create_user(
			username="dashboard_teacher",
			email="dashboard-teacher@example.test",
			password=TEST_PASSWORD,
			first_name="Teacher",
			role=User.Role.TEACHER,
			teacher_status=User.TeacherStatus.APPROVED,
		)
		self.pending_teacher = User.objects.create_user(
			username="dashboard_pending_teacher",
			email="dashboard-pending@example.test",
			password=TEST_PASSWORD,
			role=User.Role.TEACHER,
			teacher_status=User.TeacherStatus.PENDING,
		)
		self.admin = User.objects.create_superuser(
			username="dashboard_admin",
			email="dashboard-admin@example.test",
			password=TEST_PASSWORD,
		)

	def test_student_dashboard_renders_and_only_student_can_access(self):
		self.client.force_login(self.student)
		response = self.client.get(reverse("student_dashboard"))
		self.assertEqual(response.status_code, 200)
		self.assertTemplateUsed(response, "dashboard/student_dashboard.html")
		self.assertContains(response, "Welcome back, Student")
		self.client.force_login(self.approved_teacher)
		self.assertEqual(self.client.get(reverse("student_dashboard")).status_code, 403)

	def test_student_dashboard_lists_assigned_examinations(self):
		teacher = User.objects.create_user(
			username="dashboard_exam_teacher",
			email="dashboard-exam-teacher@example.test",
			password=TEST_PASSWORD,
			first_name="Exam",
			last_name="Teacher",
			role=User.Role.TEACHER,
			teacher_status=User.TeacherStatus.APPROVED,
		)
		category = CourseCategory.objects.create(name="Assessment")
		subject = Subject.objects.create(name="Data Structures", subject_code="DS201", department="CSE", semester=4)
		course = Course.objects.create(
			title="Algorithms 101",
			description="Algorithms course",
			category=category,
			subject=subject,
			teacher=teacher,
			difficulty_level=Course.DifficultyLevel.BEGINNER,
			duration="6 weeks",
			status=Course.Status.PUBLISHED,
		)
		Enrollment.objects.create(student=self.student, course=course, status=Enrollment.Status.ACTIVE)
		exam = Examination.objects.create(
			title="Midterm Assessment",
			description="Assessment for algorithms",
			teacher=teacher,
			course=course,
			subject=subject,
			semester=subject.semester,
			duration_minutes=45,
			passing_percentage=50,
			status=Examination.Status.PUBLISHED,
			max_attempts=1,
		)
		ExamAssignment.objects.create(
			exam=exam,
			course=course,
			student=self.student,
			teacher=teacher,
			status=ExamAssignment.Status.ACTIVE,
		)
		self.client.force_login(self.student)
		response = self.client.get(reverse("student_dashboard"))
		self.assertEqual(response.status_code, 200)
		self.assertContains(response, "My Examinations")
		self.assertContains(response, "Available")
		self.assertContains(response, exam.title)
		self.assertContains(response, "Start Exam")
		self.assertContains(response, reverse("examinations:instructions", args=(exam.pk,)))

	def test_student_dashboard_shows_start_continue_and_result_actions_for_exam_statuses(self):
		teacher = User.objects.create_user(
			username="dashboard_status_teacher",
			email="dashboard-status-teacher@example.test",
			password=TEST_PASSWORD,
			first_name="Status",
			last_name="Teacher",
			role=User.Role.TEACHER,
			teacher_status=User.TeacherStatus.APPROVED,
		)
		category = CourseCategory.objects.create(name="Assessment Center")
		subject = Subject.objects.create(name="Applied Machine Learning", subject_code="AML201", department="CSE", semester=5)
		course = Course.objects.create(
			title="Applied Machine Learning",
			description="ML course",
			category=category,
			subject=subject,
			teacher=teacher,
			difficulty_level=Course.DifficultyLevel.BEGINNER,
			duration="8 weeks",
			status=Course.Status.PUBLISHED,
		)
		Enrollment.objects.create(student=self.student, course=course, status=Enrollment.Status.ACTIVE)
		available_exam = Examination.objects.create(
			title="Internal Test",
			description="Available exam",
			teacher=teacher,
			course=course,
			subject=subject,
			semester=subject.semester,
			duration_minutes=20,
			passing_percentage=50,
			status=Examination.Status.PUBLISHED,
			max_attempts=1,
		)
		in_progress_exam = Examination.objects.create(
			title="Internal Test In Progress",
			description="In progress exam",
			teacher=teacher,
			course=course,
			subject=subject,
			semester=subject.semester,
			duration_minutes=60,
			passing_percentage=50,
			status=Examination.Status.PUBLISHED,
			max_attempts=1,
		)
		completed_exam = Examination.objects.create(
			title="Internal Test Completed",
			description="Completed exam",
			teacher=teacher,
			course=course,
			subject=subject,
			semester=subject.semester,
			duration_minutes=30,
			passing_percentage=50,
			status=Examination.Status.PUBLISHED,
			max_attempts=1,
		)
		ExamAssignment.objects.create(exam=available_exam, course=course, student=self.student, teacher=teacher, status=ExamAssignment.Status.ACTIVE)
		ExamAssignment.objects.create(exam=in_progress_exam, course=course, student=self.student, teacher=teacher, status=ExamAssignment.Status.ACTIVE)
		ExamAssignment.objects.create(exam=completed_exam, course=course, student=self.student, teacher=teacher, status=ExamAssignment.Status.ACTIVE)
		ExamAttempt.objects.create(
			examination=in_progress_exam,
			assignment=ExamAssignment.objects.get(exam=in_progress_exam, student=self.student),
			student=self.student,
			started_at=timezone.now(),
			expires_at=timezone.now() + timedelta(minutes=30),
			status=ExamAttempt.Status.IN_PROGRESS,
		)
		ExamAttempt.objects.create(
			examination=completed_exam,
			assignment=ExamAssignment.objects.get(exam=completed_exam, student=self.student),
			student=self.student,
			started_at=timezone.now() - timedelta(days=1),
			expires_at=timezone.now() + timedelta(minutes=30),
			status=ExamAttempt.Status.SUBMITTED,
			submitted_at=timezone.now(),
		)
		self.client.force_login(self.student)
		response = self.client.get(reverse("student_dashboard"))
		self.assertEqual(response.status_code, 200)
		self.assertContains(response, "Start Exam")
		self.assertContains(response, "Continue Exam")
		self.assertContains(response, "View Result")

	def test_teacher_dashboard_requires_approved_teacher_role(self):
		self.client.force_login(self.approved_teacher)
		response = self.client.get(reverse("teacher_dashboard"))
		self.assertEqual(response.status_code, 200)
		self.assertTemplateUsed(response, "dashboard/teacher_dashboard.html")
		self.assertEqual(self.client.get(reverse("admin_dashboard")).status_code, 403)
		self.client.force_login(self.pending_teacher)
		self.assertEqual(self.client.get(reverse("teacher_dashboard")).status_code, 403)
		self.assertEqual(self.client.get(reverse("teacher_pending")).status_code, 200)

	def test_teacher_dashboard_uses_real_exam_actions_and_removes_placeholder_text(self):
		self.client.force_login(self.approved_teacher)
		response = self.client.get(reverse("teacher_dashboard"))
		self.assertEqual(response.status_code, 200)
		self.assertContains(response, "Create Examination")
		self.assertContains(response, "Manage Examinations")
		self.assertContains(response, "View Examination Results")
		self.assertNotContains(response, "Not available yet")
		self.assertNotContains(response, "Create Quiz")
		self.assertNotContains(response, "Quiz tools are coming soon")

	def test_admin_dashboard_requires_django_admin_permissions(self):
		self.client.force_login(self.student)
		self.assertEqual(self.client.get(reverse("admin_dashboard")).status_code, 403)
		self.client.force_login(self.admin)
		response = self.client.get(reverse("admin_dashboard"))
		self.assertEqual(response.status_code, 200)
		self.assertTemplateUsed(response, "dashboard/admin_dashboard.html")

	def test_staff_without_view_permission_cannot_open_admin_dashboard(self):
		staff_user = User.objects.create_user(
			username="dashboard_limited_staff",
			email="dashboard-limited@example.test",
			password=TEST_PASSWORD,
			is_staff=True,
		)
		self.client.force_login(staff_user)
		self.assertEqual(self.client.get(reverse("admin_dashboard")).status_code, 403)

	def test_unauthenticated_dashboard_requests_redirect_to_login(self):
		for name in ("student_dashboard", "teacher_dashboard", "admin_dashboard"):
			response = self.client.get(reverse(name))
			self.assertEqual(response.status_code, 302)
			self.assertIn(reverse("login_ui"), response.url)

	def test_dashboard_login_and_logout_regression(self):
		response = self.client.post(reverse("login_ui"), {
			"username": self.student.username,
			"password": TEST_PASSWORD,
		})
		self.assertRedirects(response, reverse("student_dashboard"))
		response = self.client.post(reverse("logout"))
		self.assertRedirects(response, reverse("home"))
		self.assertEqual(self.client.get(reverse("student_dashboard")).status_code, 302)


class AdminDashboardDataTests(TestCase):
	def setUp(self):
		self.student = User.objects.create_user(
			username="stats_student",
			email="stats-student@example.test",
			password=TEST_PASSWORD,
			role=User.Role.STUDENT,
		)
		self.approved_teacher = User.objects.create_user(
			username="stats_approved_teacher",
			email="stats-approved@example.test",
			password=TEST_PASSWORD,
			role=User.Role.TEACHER,
			teacher_status=User.TeacherStatus.APPROVED,
		)
		self.pending_teacher = User.objects.create_user(
			username="stats_pending_teacher",
			email="stats-pending@example.test",
			password=TEST_PASSWORD,
			role=User.Role.TEACHER,
			teacher_status=User.TeacherStatus.PENDING,
		)

	def test_admin_statistics_are_real_user_counts_and_chart_values(self):
		data = get_admin_dashboard_data()
		stats = {stat["label"]: stat["value"] for stat in data["stats"]}
		self.assertEqual(stats["Registered Users"], User.objects.count())
		self.assertEqual(stats["Students"], 1)
		self.assertEqual(stats["Teachers"], 2)
		self.assertEqual(stats["Approved Teachers"], 1)
		self.assertEqual(stats["Pending Approvals"], 1)
		self.assertEqual(stats["Total Courses"], 0)
		self.assertEqual(stats["Published Courses"], 0)
		self.assertEqual(stats["Draft Courses"], 0)
		self.assertEqual(stats["Archived Courses"], 0)
		self.assertEqual(stats["Total Study Materials"], 0)
		self.assertEqual(stats["PDF Materials"], 0)
		self.assertEqual(stats["Video Lectures"], 0)
		self.assertEqual(sum(item["value"] for item in data["role_chart"]), User.objects.count())
		self.assertEqual(sum(item["value"] for item in data["monthly_registrations"]), User.objects.count())
		teacher_statuses = {item["label"]: item["value"] for item in data["teacher_status_chart"]}
		self.assertEqual(teacher_statuses["Approved"], 1)
		self.assertEqual(teacher_statuses["Pending approval"], 1)
		self.assertEqual(list(data["pending_teachers"]), [self.pending_teacher])

	def test_dashboard_renders_json_script_data_and_pending_actions(self):
		admin = User.objects.create_superuser(
			username="stats_admin",
			email="stats-admin@example.test",
			password=TEST_PASSWORD,
		)
		self.client.force_login(admin)
		response = self.client.get(reverse("admin_dashboard"))
		self.assertEqual(response.status_code, 200)
		self.assertContains(response, 'id="admin-role-chart-data"')
		self.assertContains(response, 'id="admin-monthly-chart-data"')
		self.assertContains(response, 'id="admin-teacher-chart-data"')
		self.assertContains(response, "stats_pending_teacher")
		self.assertContains(response, 'name="decision" value="approve"')
		self.assertContains(response, 'name="decision" value="reject"')

	def test_empty_database_has_no_fake_chart_or_course_data(self):
		User.objects.all().delete()
		data = get_admin_dashboard_data()
		self.assertEqual(data["stats"][0]["value"], 0)
		self.assertEqual(data["stats"][1]["value"], 0)
		self.assertEqual(data["role_chart"], [])
		self.assertEqual(data["monthly_registrations"], [])
		self.assertEqual(data["teacher_status_chart"], [])
		self.assertEqual(len(data["recent_users"]), 0)
		self.assertEqual(len(data["pending_teachers"]), 0)

	def test_recent_users_are_paginated(self):
		for index in range(12):
			User.objects.create_user(
				username=f"recent_user_{index}",
				email=f"recent_{index}@example.test",
				password=TEST_PASSWORD,
			)
		first_page = get_admin_dashboard_data(page_number=1)["recent_users"]
		second_page = get_admin_dashboard_data(page_number=2)["recent_users"]
		self.assertEqual(len(first_page), 10)
		self.assertEqual(len(second_page), 5)

	def test_admin_dashboard_teacher_review_requires_post_and_change_permission(self):
		teacher = self.pending_teacher
		self.client.force_login(User.objects.create_superuser(
			username="review_admin",
			email="review-admin@example.test",
			password=TEST_PASSWORD,
		))
		review_url = reverse("review_teacher", kwargs={"user_id": teacher.pk})
		self.assertEqual(self.client.get(review_url).status_code, 405)
		response = self.client.post(review_url, {"decision": "approve"})
		self.assertRedirects(response, reverse("admin_dashboard"))
		teacher.refresh_from_db()
		self.assertEqual(teacher.teacher_status, User.TeacherStatus.APPROVED)
		self.assertFalse(teacher.is_staff)

	def test_view_only_staff_can_view_but_cannot_approve_teachers(self):
		teacher = self.pending_teacher
		staff_user = User.objects.create_user(
			username="view_only_staff",
			email="view-only@example.test",
			password=TEST_PASSWORD,
			is_staff=True,
		)
		view_permission = Permission.objects.get(
			content_type__app_label="accounts",
			codename="view_user",
		)
		staff_user.user_permissions.add(view_permission)
		self.client.force_login(staff_user)
		response = self.client.get(reverse("admin_dashboard"))
		self.assertEqual(response.status_code, 200)
		self.assertContains(response, "View only")
		self.assertNotContains(response, 'name="decision" value="approve"')
		review_url = reverse("review_teacher", kwargs={"user_id": teacher.pk})
		self.assertEqual(self.client.post(review_url, {"decision": "approve"}).status_code, 403)
		teacher.refresh_from_db()
		self.assertEqual(teacher.teacher_status, User.TeacherStatus.PENDING)

	def test_dashboard_teacher_review_rejects_invalid_decision_and_missing_csrf(self):
		teacher = self.pending_teacher
		admin = User.objects.create_superuser(
			username="csrf_review_admin",
			email="csrf-review-admin@example.test",
			password=TEST_PASSWORD,
		)
		url = reverse("review_teacher", kwargs={"user_id": teacher.pk})
		self.client.force_login(admin)
		self.client.post(url, {"decision": "make_staff"})
		teacher.refresh_from_db()
		self.assertEqual(teacher.teacher_status, User.TeacherStatus.PENDING)
		csrf_client = Client(enforce_csrf_checks=True)
		csrf_client.force_login(admin)
		self.assertEqual(csrf_client.post(url, {"decision": "approve"}).status_code, 403)
