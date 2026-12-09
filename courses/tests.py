from io import BytesIO
from tempfile import TemporaryDirectory

from django.contrib import admin
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from PIL import Image

from accounts.models import User
from dashboard.services import get_admin_dashboard_data, get_student_dashboard_data, get_teacher_dashboard_data

from .admin import CourseAdmin
from .forms import CourseForm
from .models import Course, CourseCategory, Subject, validate_course_thumbnail_size


PASSWORD = "K9!nD4#sP8@wR"


class CourseManagementTests(TestCase):
	def setUp(self):
		self.teacher = User.objects.create_user(
			username="course_teacher",
			email="course-teacher@example.test",
			password=PASSWORD,
			role=User.Role.TEACHER,
			teacher_status=User.TeacherStatus.APPROVED,
		)
		self.other_teacher = User.objects.create_user(
			username="other_course_teacher",
			email="other-teacher@example.test",
			password=PASSWORD,
			role=User.Role.TEACHER,
			teacher_status=User.TeacherStatus.APPROVED,
		)
		self.pending_teacher = User.objects.create_user(
			username="pending_course_teacher",
			email="pending-course-teacher@example.test",
			password=PASSWORD,
			role=User.Role.TEACHER,
			teacher_status=User.TeacherStatus.PENDING,
		)
		self.student = User.objects.create_user(
			username="course_student",
			email="course-student@example.test",
			password=PASSWORD,
			role=User.Role.STUDENT,
		)
		self.category = CourseCategory.objects.create(name="Programming")
		self.other_category = CourseCategory.objects.create(name="Data Science")
		self.subject = Subject.objects.create(
			name="Python Programming",
			subject_code="CS101",
			department="Computer Science",
			semester=1,
		)
		self.other_subject = Subject.objects.create(
			name="Data Analysis",
			subject_code="DS201",
			department="Data Science",
			semester=4,
		)

	def make_course(self, **overrides):
		values = {
			"title": "Python Foundations",
			"description": "Learn Python fundamentals.",
			"category": self.category,
			"subject": self.subject,
			"teacher": self.teacher,
			"difficulty_level": Course.DifficultyLevel.BEGINNER,
			"duration": "8 weeks",
			"status": Course.Status.DRAFT,
		}
		values.update(overrides)
		return Course.objects.create(**values)

	def course_form_data(self, **overrides):
		data = {
			"title": "Created Course",
			"description": "A complete course description.",
			"category": self.category.pk,
			"subject": self.subject.pk,
			"difficulty_level": Course.DifficultyLevel.BEGINNER,
			"duration": "6 weeks",
			"status": Course.Status.DRAFT,
		}
		data.update(overrides)
		return data

	def test_approved_teacher_can_create_course_and_teacher_is_server_assigned(self):
		self.client.force_login(self.teacher)
		response = self.client.post(reverse("courses:create"), self.course_form_data(teacher=self.other_teacher.pk))
		self.assertEqual(response.status_code, 302)
		course = Course.objects.get(title="Created Course")
		self.assertEqual(course.teacher, self.teacher)
		self.assertEqual(course.slug, "created-course")
		self.assertRedirects(response, reverse("courses:detail", kwargs={"slug": course.slug}))

	def test_pending_teacher_and_student_cannot_create_courses(self):
		for user in (self.pending_teacher, self.student):
			self.client.force_login(user)
			response = self.client.post(reverse("courses:create"), self.course_form_data())
			self.assertEqual(response.status_code, 403)
		self.assertEqual(Course.objects.count(), 0)

	def test_teacher_can_edit_owned_course(self):
		course = self.make_course()
		self.client.force_login(self.teacher)
		response = self.client.post(
			reverse("courses:edit", kwargs={"slug": course.slug}),
			self.course_form_data(title="Updated Foundations", teacher=self.other_teacher.pk),
		)
		self.assertEqual(response.status_code, 302)
		course.refresh_from_db()
		self.assertEqual(course.title, "Updated Foundations")
		self.assertEqual(course.teacher, self.teacher)

	def test_teacher_can_delete_owned_course_only_after_post_confirmation(self):
		course = self.make_course()
		self.client.force_login(self.teacher)
		url = reverse("courses:delete", kwargs={"slug": course.slug})
		self.assertEqual(self.client.get(url).status_code, 200)
		self.assertTrue(Course.objects.filter(pk=course.pk).exists())
		response = self.client.post(url)
		self.assertRedirects(response, reverse("courses:teacher_courses"))
		self.assertFalse(Course.objects.filter(pk=course.pk).exists())

	def test_teacher_cannot_edit_or_delete_another_teachers_course(self):
		course = self.make_course(teacher=self.other_teacher)
		self.client.force_login(self.teacher)
		for name in ("courses:edit", "courses:delete"):
			url = reverse(name, kwargs={"slug": course.slug})
			self.assertEqual(self.client.get(url).status_code, 404)
			self.assertEqual(self.client.post(url, self.course_form_data()).status_code, 404)

	def test_publish_unpublish_and_archive_are_post_only(self):
		course = self.make_course()
		self.client.force_login(self.teacher)
		url = reverse("courses:status", kwargs={"slug": course.slug})
		self.assertEqual(self.client.get(url).status_code, 405)
		for action, expected in (
			("publish", Course.Status.PUBLISHED),
			("unpublish", Course.Status.DRAFT),
			("archive", Course.Status.ARCHIVED),
		):
			self.client.post(url, {"action": action})
			course.refresh_from_db()
			self.assertEqual(course.status, expected)

	def test_status_actions_cannot_change_another_teachers_course(self):
		course = self.make_course(teacher=self.other_teacher)
		self.client.force_login(self.teacher)
		url = reverse("courses:status", kwargs={"slug": course.slug})
		self.assertEqual(self.client.post(url, {"action": "publish"}).status_code, 404)
		course.refresh_from_db()
		self.assertEqual(course.status, Course.Status.DRAFT)

	def test_state_changing_course_actions_require_csrf_token(self):
		course = self.make_course()
		csrf_client = Client(enforce_csrf_checks=True)
		csrf_client.force_login(self.teacher)
		url = reverse("courses:status", kwargs={"slug": course.slug})
		self.assertEqual(csrf_client.post(url, {"action": "publish"}).status_code, 403)
		course.refresh_from_db()
		self.assertEqual(course.status, Course.Status.DRAFT)

	def test_draft_and_archived_courses_are_hidden_from_students(self):
		draft = self.make_course(title="Hidden draft")
		archived = self.make_course(title="Hidden archive", status=Course.Status.ARCHIVED)
		self.client.force_login(self.student)
		response = self.client.get(reverse("courses"))
		self.assertContains(response, "No courses are available yet. Please check back soon.")
		self.assertNotContains(response, draft.title)
		self.assertNotContains(response, archived.title)
		self.assertEqual(self.client.get(reverse("courses:detail", kwargs={"slug": draft.slug})).status_code, 403)

	def test_published_course_catalog_and_detail_are_database_backed(self):
		published = self.make_course(title="Visible Course", status=Course.Status.PUBLISHED)
		self.make_course(title="Not Visible", status=Course.Status.DRAFT)
		response = self.client.get(reverse("courses"))
		self.assertContains(response, published.title)
		self.assertContains(response, self.teacher.username)
		self.assertNotContains(response, "Not Visible")
		detail = self.client.get(reverse("courses:detail", kwargs={"slug": published.slug}))
		self.assertEqual(detail.status_code, 200)
		self.assertContains(detail, published.subject.department)
		self.assertContains(detail, "Course curriculum")

	def test_catalog_search_and_category_semester_filters(self):
		matching = self.make_course(
			title="Data Science Intro",
			category=self.other_category,
			subject=self.other_subject,
			status=Course.Status.PUBLISHED,
		)
		self.make_course(title="Unrelated Programming", status=Course.Status.PUBLISHED)
		search_response = self.client.get(reverse("courses"), {"q": "Data Science"})
		self.assertContains(search_response, matching.title)
		self.assertNotContains(search_response, "Unrelated Programming")
		category_response = self.client.get(reverse("courses"), {"category": self.other_category.pk})
		self.assertContains(category_response, matching.title)
		self.assertNotContains(category_response, "Unrelated Programming")
		semester_response = self.client.get(reverse("courses"), {"semester": "4"})
		self.assertContains(semester_response, matching.title)
		self.assertNotContains(semester_response, "Unrelated Programming")

	def test_catalog_filters_subject_and_difficulty(self):
		course = self.make_course(
			title="Advanced Python",
			difficulty_level=Course.DifficultyLevel.ADVANCED,
			status=Course.Status.PUBLISHED,
		)
		response = self.client.get(reverse("courses"), {
			"subject": self.subject.pk,
			"difficulty": Course.DifficultyLevel.ADVANCED,
		})
		self.assertContains(response, course.title)

	def test_catalog_paginates_database_courses(self):
		for index in range(13):
			self.make_course(title=f"Paged Course {index}", status=Course.Status.PUBLISHED)
		first_page = self.client.get(reverse("courses"))
		self.assertEqual(first_page.context["courses"].paginator.num_pages, 2)
		self.assertEqual(len(first_page.context["courses"]), 12)
		second_page = self.client.get(reverse("courses"), {"page": "2"})
		self.assertEqual(len(second_page.context["courses"]), 1)

	def test_course_form_requires_fields_and_validates_thumbnail_extension_and_size(self):
		form = CourseForm(data={})
		self.assertFalse(form.is_valid())
		invalid_extension = SimpleUploadedFile("thumbnail.gif", b"not an image", content_type="image/gif")
		form = CourseForm(data=self.course_form_data(), files={"thumbnail": invalid_extension})
		self.assertFalse(form.is_valid())
		self.assertIn("thumbnail", form.errors)
		large_file = SimpleUploadedFile("large.png", b"x" * (5 * 1024 * 1024 + 1), content_type="image/png")
		with self.assertRaises(ValidationError):
			validate_course_thumbnail_size(large_file)

	def test_course_form_accepts_valid_thumbnail_image(self):
		image_bytes = BytesIO()
		Image.new("RGB", (4, 4), color="blue").save(image_bytes, format="PNG")
		image = SimpleUploadedFile("thumbnail.png", image_bytes.getvalue(), content_type="image/png")
		form = CourseForm(data=self.course_form_data(), files={"thumbnail": image})
		self.assertTrue(form.is_valid(), form.errors)

	def test_teacher_thumbnail_upload_is_stored_and_shown_on_course_detail(self):
		image_bytes = BytesIO()
		Image.new("RGB", (4, 4), color="blue").save(image_bytes, format="PNG")
		image = SimpleUploadedFile("course-thumbnail.png", image_bytes.getvalue(), content_type="image/png")
		self.client.force_login(self.teacher)

		with TemporaryDirectory() as media_root, override_settings(MEDIA_ROOT=media_root):
			response = self.client.post(
				reverse("courses:create"),
				{**self.course_form_data(), "thumbnail": image},
			)
			self.assertEqual(response.status_code, 302)
			course = Course.objects.get(title="Created Course")
			self.assertTrue(course.thumbnail.storage.exists(course.thumbnail.name))
			detail = self.client.get(reverse("courses:detail", kwargs={"slug": course.slug}))
			self.assertContains(detail, course.thumbnail.url)

	def test_teacher_dashboard_uses_real_owned_course_statistics(self):
		self.make_course(status=Course.Status.PUBLISHED)
		self.make_course(title="Draft Course")
		self.make_course(title="Archived Course", status=Course.Status.ARCHIVED)
		self.make_course(title="Other Teacher Course", teacher=self.other_teacher)
		data = get_teacher_dashboard_data(self.teacher)
		stats = {stat["label"]: stat["value"] for stat in data["stats"]}
		self.assertEqual(stats["Total Courses"], 3)
		self.assertEqual(stats["Published Courses"], 1)
		self.assertEqual(stats["Draft Courses"], 1)
		self.assertEqual(stats["Archived Courses"], 1)
		self.assertEqual(len(data["courses"]), 3)

	def test_student_dashboard_lists_only_recent_published_courses(self):
		published = self.make_course(status=Course.Status.PUBLISHED)
		self.make_course(title="Draft in dashboard")
		data = get_student_dashboard_data(self.student)
		self.assertEqual(list(data["explore_courses"]), [published])
		stats = {stat["label"]: stat["value"] for stat in data["stats"]}
		self.assertEqual(stats["Published Courses"], 1)
		self.assertEqual(stats["Completed Courses"], 0)

	def test_admin_dashboard_course_statistics_and_admin_management(self):
		self.make_course(status=Course.Status.PUBLISHED)
		self.make_course(title="Admin Draft")
		self.make_course(title="Admin Archived", status=Course.Status.ARCHIVED)
		admin_user = User.objects.create_superuser(
			username="course_admin", email="course-admin@example.test", password=PASSWORD,
		)
		data = get_admin_dashboard_data()
		stats = {stat["label"]: stat["value"] for stat in data["stats"]}
		self.assertEqual(stats["Total Courses"], 3)
		self.assertEqual(stats["Published Courses"], 1)
		self.assertEqual(stats["Draft Courses"], 1)
		self.assertEqual(stats["Archived Courses"], 1)
		self.client.force_login(admin_user)
		self.assertEqual(self.client.get(reverse("admin:courses_course_changelist")).status_code, 200)
		self.assertEqual(self.client.get(reverse("admin:courses_coursecategory_changelist")).status_code, 200)
		self.assertEqual(self.client.get(reverse("admin:courses_subject_changelist")).status_code, 200)

	def test_admin_course_actions_publish_and_archive_records(self):
		course = self.make_course()
		admin_user = User.objects.create_superuser(
			username="course_action_admin", email="course-action@example.test", password=PASSWORD,
		)
		self.client.force_login(admin_user)
		url = reverse("admin:courses_course_changelist")
		self.client.post(url, {"action": "publish_courses", "_selected_action": [course.pk], "index": 0})
		course.refresh_from_db()
		self.assertEqual(course.status, Course.Status.PUBLISHED)
		self.client.post(url, {"action": "archive_courses", "_selected_action": [course.pk], "index": 0})
		course.refresh_from_db()
		self.assertEqual(course.status, Course.Status.ARCHIVED)
		self.assertIsInstance(admin.site._registry[Course], CourseAdmin)
