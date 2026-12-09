from tempfile import TemporaryDirectory

import pymupdf
from django.contrib import admin
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from accounts.models import User
from courses.models import Course, CourseCategory, Subject
from dashboard.services import get_admin_dashboard_data, get_student_dashboard_data, get_teacher_dashboard_data

from .admin import StudyMaterialAdmin
from .models import StudyMaterial
from .validators import youtube_embed_url


PASSWORD = "K9!nD4#sP8@wR"
MP4_BYTES = (
	b"\x00\x00\x00\x10ftypisom\x00\x00\x00\x00"
	b"\x00\x00\x00\x08moov"
	b"\x00\x00\x00\x09mdatx"
)


class StudyMaterialManagementTests(TestCase):
	def setUp(self):
		self.temp_storage = TemporaryDirectory()
		self.storage_settings = override_settings(PRIVATE_MEDIA_ROOT=self.temp_storage.name)
		self.storage_settings.enable()
		self.addCleanup(self.storage_settings.disable)
		self.addCleanup(self.temp_storage.cleanup)

		self.teacher = User.objects.create_user(
			username="material_teacher", email="material-teacher@example.test", password=PASSWORD,
			role=User.Role.TEACHER, teacher_status=User.TeacherStatus.APPROVED,
		)
		self.other_teacher = User.objects.create_user(
			username="material_other_teacher", email="material-other@example.test", password=PASSWORD,
			role=User.Role.TEACHER, teacher_status=User.TeacherStatus.APPROVED,
		)
		self.pending_teacher = User.objects.create_user(
			username="material_pending_teacher", email="material-pending@example.test", password=PASSWORD,
			role=User.Role.TEACHER, teacher_status=User.TeacherStatus.PENDING,
		)
		self.student = User.objects.create_user(
			username="material_student", email="material-student@example.test", password=PASSWORD,
			role=User.Role.STUDENT,
		)
		self.admin_user = User.objects.create_superuser(
			username="material_admin", email="material-admin@example.test", password=PASSWORD,
		)
		self.category = CourseCategory.objects.create(name="Material Category")
		self.subject = Subject.objects.create(
			name="Material Subject", subject_code="MAT101", department="CSE", semester=2,
		)
		self.other_subject = Subject.objects.create(
			name="Different Subject", subject_code="MAT202", department="ISE", semester=4,
		)
		self.course = self.make_course(self.teacher, "Teacher Course", self.subject)
		self.other_course = self.make_course(self.other_teacher, "Other Course", self.other_subject)

	def tearDown(self):
		for material in StudyMaterial.objects.all():
			material.delete()

	@staticmethod
	def make_course(teacher, title, subject):
		return Course.objects.create(
			title=title,
			description="Course details",
			category=CourseCategory.objects.get(name="Material Category"),
			subject=subject,
			teacher=teacher,
			difficulty_level=Course.DifficultyLevel.BEGINNER,
			duration="4 weeks",
			status=Course.Status.PUBLISHED,
		)

	@staticmethod
	def pdf_upload(name="notes.pdf"):
		document = pymupdf.open()
		document.new_page()
		return SimpleUploadedFile(name, document.tobytes(), content_type="application/pdf")

	@staticmethod
	def mp4_upload(name="lesson.mp4"):
		return SimpleUploadedFile(name, MP4_BYTES, content_type="video/mp4")

	def material_data(self, **overrides):
		data = {
			"title": "Study Notes",
			"description": "A complete set of revision notes.",
			"course": self.course.pk,
			"subject": self.subject.pk,
			"semester": self.subject.semester,
			"material_type": StudyMaterial.MaterialType.PDF,
			"status": StudyMaterial.Status.PUBLISHED,
		}
		data.update(overrides)
		return data

	def create_pdf_material(self, **overrides):
		values = {
			"title": "Study Notes",
			"description": "Course notes",
			"course": self.course,
			"subject": self.subject,
			"semester": self.subject.semester,
			"uploaded_by": self.teacher,
			"material_type": StudyMaterial.MaterialType.PDF,
			"pdf_file": self.pdf_upload(),
			"status": StudyMaterial.Status.PUBLISHED,
		}
		values.update(overrides)
		material = StudyMaterial(**values)
		material.full_clean()
		material.save()
		return material

	def test_approved_teacher_can_upload_valid_pdf_to_owned_course(self):
		self.client.force_login(self.teacher)
		response = self.client.post(
			reverse("materials:create"),
			{**self.material_data(), "pdf_file": self.pdf_upload()},
		)
		self.assertEqual(response.status_code, 302)
		material = StudyMaterial.objects.get(title="Study Notes")
		self.assertEqual(material.uploaded_by, self.teacher)
		self.assertEqual(material.course, self.course)
		self.assertTrue(material.pdf_file.storage.exists(material.pdf_file.name))
		self.assertGreater(material.file_size, 0)

	def test_pending_teacher_student_and_anonymous_users_cannot_upload(self):
		url = reverse("materials:create")
		for user in (self.pending_teacher, self.student):
			self.client.force_login(user)
			self.assertEqual(self.client.post(url, self.material_data()).status_code, 403)
		self.client.logout()
		self.assertEqual(self.client.post(url, self.material_data()).status_code, 302)
		self.assertEqual(StudyMaterial.objects.count(), 0)

	def test_pending_teacher_cannot_manage_materials(self):
		material = self.create_pdf_material()
		self.client.force_login(self.pending_teacher)
		self.assertEqual(self.client.get(reverse("materials:teacher_materials")).status_code, 403)
		self.assertEqual(self.client.get(reverse("materials:edit", args=(material.pk,))).status_code, 403)
		self.assertEqual(self.client.get(reverse("materials:delete", args=(material.pk,))).status_code, 403)
		self.assertEqual(self.client.post(reverse("materials:delete", args=(material.pk,))).status_code, 403)

	def test_upload_requires_csrf_token(self):
		csrf_client = Client(enforce_csrf_checks=True)
		csrf_client.force_login(self.teacher)
		response = csrf_client.post(reverse("materials:create"), self.material_data())
		self.assertEqual(response.status_code, 403)
		self.assertEqual(StudyMaterial.objects.count(), 0)

	def test_invalid_pdf_structure_and_extension_are_rejected(self):
		self.client.force_login(self.teacher)
		for upload in (
			SimpleUploadedFile("not-a-pdf.pdf", b"plain text", content_type="application/pdf"),
			SimpleUploadedFile("notes.txt", b"%PDF-1.7 fake", content_type="text/plain"),
		):
			response = self.client.post(reverse("materials:create"), {**self.material_data(), "pdf_file": upload})
			self.assertEqual(response.status_code, 200)
			self.assertContains(response, "PDF")
		self.assertEqual(StudyMaterial.objects.count(), 0)

	def test_oversized_pdf_is_rejected(self):
		self.client.force_login(self.teacher)
		large_pdf = SimpleUploadedFile(
			"large.pdf", b"x" * (20 * 1024 * 1024 + 1), content_type="application/pdf",
		)
		response = self.client.post(reverse("materials:create"), {**self.material_data(), "pdf_file": large_pdf})
		self.assertEqual(response.status_code, 200)
		self.assertContains(response, "20 MB")

	def test_approved_teacher_can_upload_mp4_video(self):
		self.client.force_login(self.teacher)
		data = self.material_data(material_type=StudyMaterial.MaterialType.VIDEO)
		response = self.client.post(reverse("materials:create"), {**data, "video_file": self.mp4_upload()})
		self.assertEqual(response.status_code, 302)
		material = StudyMaterial.objects.get(title="Study Notes")
		self.assertEqual(material.material_type, StudyMaterial.MaterialType.VIDEO)
		self.assertEqual(material.file_size, len(MP4_BYTES))

	def test_invalid_video_extension_and_structure_are_rejected(self):
		self.client.force_login(self.teacher)
		data = self.material_data(material_type=StudyMaterial.MaterialType.VIDEO)
		invalid_uploads = (
			SimpleUploadedFile("lesson.avi", b"\x00\x00\x00\x18ftypmp42", content_type="video/mp4"),
			SimpleUploadedFile("lesson.mp4", b"not an mp4", content_type="video/mp4"),
		)
		for upload in invalid_uploads:
			response = self.client.post(reverse("materials:create"), {**data, "video_file": upload})
			self.assertEqual(response.status_code, 200)
		self.assertEqual(StudyMaterial.objects.count(), 0)

	def test_external_video_urls_are_validated_and_embedded_safely(self):
		self.assertEqual(youtube_embed_url("https://youtu.be/dQw4w9WgXcQ"), "https://www.youtube-nocookie.com/embed/dQw4w9WgXcQ")
		self.assertEqual(youtube_embed_url("https://youtube.com.evil.test/watch?v=dQw4w9WgXcQ"), "")
		self.client.force_login(self.teacher)
		data = self.material_data(material_type=StudyMaterial.MaterialType.VIDEO)
		response = self.client.post(
			reverse("materials:create"),
			{**data, "video_url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ"},
		)
		self.assertEqual(response.status_code, 302)
		material = StudyMaterial.objects.get()
		self.assertEqual(material.video_embed_url, "https://www.youtube-nocookie.com/embed/dQw4w9WgXcQ")

	def test_course_ownership_is_enforced_for_upload_edit_and_delete(self):
		self.client.force_login(self.teacher)
		response = self.client.post(
			reverse("materials:create"),
			{**self.material_data(course=self.other_course.pk, subject=self.other_subject.pk, semester=4), "pdf_file": self.pdf_upload()},
		)
		self.assertEqual(response.status_code, 200)
		material = self.create_pdf_material()
		self.client.force_login(self.other_teacher)
		self.assertEqual(self.client.get(reverse("materials:edit", args=(material.pk,))).status_code, 404)
		self.assertEqual(self.client.post(reverse("materials:delete", args=(material.pk,))).status_code, 404)

	def test_course_subject_and_semester_must_match(self):
		material = StudyMaterial(
			title="Mismatched notes", description="Course notes", course=self.course,
			subject=self.other_subject, semester=self.other_subject.semester, uploaded_by=self.teacher,
			material_type=StudyMaterial.MaterialType.PDF, pdf_file=self.pdf_upload(),
		)
		with self.assertRaisesMessage(ValidationError, "Select the subject assigned to this course"):
			material.full_clean()

	def test_teacher_can_edit_material_and_replace_pdf(self):
		material = self.create_pdf_material()
		old_file = material.pdf_file.name
		self.client.force_login(self.teacher)
		data = self.material_data(title="Updated Notes")
		with self.captureOnCommitCallbacks(execute=True):
			response = self.client.post(
				reverse("materials:edit", args=(material.pk,)),
				{**data, "pdf_file": self.pdf_upload("replacement.pdf")},
			)
		self.assertEqual(response.status_code, 302)
		material.refresh_from_db()
		self.assertEqual(material.title, "Updated Notes")
		self.assertNotEqual(material.pdf_file.name, old_file)
		self.assertFalse(material.pdf_file.storage.exists(old_file))

	def test_teacher_can_publish_and_unpublish_owned_material(self):
		material = self.create_pdf_material(status=StudyMaterial.Status.DRAFT)
		self.client.force_login(self.teacher)
		edit_url = reverse("materials:edit", args=(material.pk,))
		data = self.material_data(status=StudyMaterial.Status.PUBLISHED)
		response = self.client.post(edit_url, data)
		self.assertEqual(response.status_code, 302)
		material.refresh_from_db()
		self.assertEqual(material.status, StudyMaterial.Status.PUBLISHED)
		data["status"] = StudyMaterial.Status.DRAFT
		response = self.client.post(edit_url, data)
		self.assertEqual(response.status_code, 302)
		material.refresh_from_db()
		self.assertEqual(material.status, StudyMaterial.Status.DRAFT)

	def test_teacher_can_switch_video_url_material_to_pdf(self):
		material = StudyMaterial(
			title="Video Resource", description="Video", course=self.course, subject=self.subject,
			semester=self.subject.semester, uploaded_by=self.teacher,
			material_type=StudyMaterial.MaterialType.VIDEO,
			video_url="https://youtu.be/dQw4w9WgXcQ", status=StudyMaterial.Status.DRAFT,
		)
		material.save()
		self.client.force_login(self.teacher)
		response = self.client.post(
			reverse("materials:edit", args=(material.pk,)),
			{**self.material_data(title="PDF Resource", status=StudyMaterial.Status.DRAFT), "pdf_file": self.pdf_upload()},
		)
		self.assertEqual(response.status_code, 302)
		material.refresh_from_db()
		self.assertEqual(material.material_type, StudyMaterial.MaterialType.PDF)
		self.assertEqual(material.video_url, "")

	def test_teacher_can_delete_material_and_private_file(self):
		material = self.create_pdf_material()
		file_name = material.pdf_file.name
		self.client.force_login(self.teacher)
		self.assertEqual(self.client.get(reverse("materials:delete", args=(material.pk,))).status_code, 200)
		with self.captureOnCommitCallbacks(execute=True):
			response = self.client.post(reverse("materials:delete", args=(material.pk,)))
		self.assertEqual(response.status_code, 302)
		self.assertFalse(StudyMaterial.objects.filter(pk=material.pk).exists())
		self.assertFalse(material.pdf_file.storage.exists(file_name))

	def test_only_published_materials_are_visible_to_students(self):
		published = self.create_pdf_material(title="Published Notes")
		draft = self.create_pdf_material(title="Draft Notes", status=StudyMaterial.Status.DRAFT)
		self.client.force_login(self.student)
		response = self.client.get(reverse("materials:list"))
		self.assertContains(response, published.title)
		self.assertNotContains(response, draft.title)
		self.assertEqual(self.client.get(reverse("materials:detail", args=(draft.pk,))).status_code, 403)
		self.assertEqual(self.client.get(reverse("materials:download", args=(draft.pk,))).status_code, 403)

	def test_anonymous_users_cannot_view_or_download_published_material(self):
		material = self.create_pdf_material()
		for route in ("materials:detail", "materials:view", "materials:download", "materials:stream"):
			response = self.client.get(reverse(route, args=(material.pk,)))
			self.assertEqual(response.status_code, 302)
			self.assertIn(reverse("login_ui"), response.url)

	def test_uploaded_video_uses_protected_stream(self):
		material = StudyMaterial(
			title="Video Resource", description="Video", course=self.course, subject=self.subject,
			semester=self.subject.semester, uploaded_by=self.teacher,
			material_type=StudyMaterial.MaterialType.VIDEO, video_file=self.mp4_upload(),
			status=StudyMaterial.Status.PUBLISHED,
		)
		material.save()
		self.client.force_login(self.student)
		player = self.client.get(reverse("materials:view", args=(material.pk,)))
		self.assertContains(player, reverse("materials:stream", args=(material.pk,)))
		stream = self.client.get(reverse("materials:stream", args=(material.pk,)))
		self.assertEqual(stream["Content-Type"], "video/mp4")
		self.assertEqual(b"".join(stream.streaming_content), MP4_BYTES)

	def test_video_stream_supports_authenticated_byte_ranges(self):
		material = StudyMaterial(
			title="Video Resource", description="Video", course=self.course, subject=self.subject,
			semester=self.subject.semester, uploaded_by=self.teacher,
			material_type=StudyMaterial.MaterialType.VIDEO, video_file=self.mp4_upload(),
			status=StudyMaterial.Status.PUBLISHED,
		)
		material.save()
		self.client.force_login(self.student)
		response = self.client.get(reverse("materials:stream", args=(material.pk,)), HTTP_RANGE="bytes=0-3")
		self.assertEqual(response.status_code, 206)
		self.assertEqual(response["Content-Range"], f"bytes 0-3/{len(MP4_BYTES)}")
		self.assertEqual(b"".join(response.streaming_content), MP4_BYTES[:4])

	def test_private_material_has_no_public_url_and_tampered_storage_key_is_rejected(self):
		material = self.create_pdf_material()
		with self.assertRaises(ValueError):
			_ = material.pdf_file.url
		self.client.force_login(self.student)
		response = self.client.get(reverse("materials:detail", args=(material.pk,)))
		self.assertNotContains(response, "/media/materials/")
		public_url = f"/media/{material.pdf_file.name}"
		self.assertEqual(self.client.get(public_url).status_code, 404)
		StudyMaterial.objects.filter(pk=material.pk).update(pdf_file="../../outside.pdf")
		self.assertEqual(self.client.get(reverse("materials:download", args=(material.pk,))).status_code, 404)

	def test_authorized_pdf_download_increments_count_once(self):
		material = self.create_pdf_material()
		self.client.force_login(self.student)
		response = self.client.get(reverse("materials:download", args=(material.pk,)))
		self.assertEqual(response.status_code, 200)
		self.assertEqual(response["Content-Type"], "application/pdf")
		self.assertIn("study-notes.pdf", response["Content-Disposition"])
		self.assertTrue(b"%PDF" in b"".join(response.streaming_content))
		material.refresh_from_db()
		self.assertEqual(material.download_count, 1)

	def test_missing_private_file_returns_404_without_exposing_path(self):
		material = self.create_pdf_material()
		material.pdf_file.storage.delete(material.pdf_file.name)
		self.client.force_login(self.student)
		response = self.client.get(reverse("materials:download", args=(material.pk,)))
		self.assertEqual(response.status_code, 404)
		self.assertNotIn(self.temp_storage.name, response.content.decode())

	def test_material_catalog_filters_department_semester_subject_course_type_and_search(self):
		matching = self.create_pdf_material(title="Calculus Notes")
		video = StudyMaterial(
			title="Algebra Video", description="Video lesson", course=self.other_course,
			subject=self.other_subject, semester=4, uploaded_by=self.other_teacher,
			material_type=StudyMaterial.MaterialType.VIDEO, video_url="https://youtu.be/dQw4w9WgXcQ",
			status=StudyMaterial.Status.PUBLISHED,
		)
		video.full_clean()
		video.save()
		self.client.force_login(self.student)
		checks = (
			({"q": "Calculus"}, matching.title, "Algebra Video"),
			({"department": "CSE"}, matching.title, "Algebra Video"),
			({"semester": "2"}, matching.title, "Algebra Video"),
			({"subject": self.subject.pk}, matching.title, "Algebra Video"),
			({"course": self.course.pk}, matching.title, "Algebra Video"),
			({"type": "video"}, "Algebra Video", matching.title),
		)
		for query, present, absent in checks:
			response = self.client.get(reverse("materials:list"), query)
			self.assertContains(response, present)
			self.assertNotContains(response, absent)

	def test_material_catalog_paginates(self):
		for index in range(13):
			material = StudyMaterial(
				title=f"Video {index}", description="Video lesson", course=self.course,
				subject=self.subject, semester=self.subject.semester, uploaded_by=self.teacher,
				material_type=StudyMaterial.MaterialType.VIDEO,
				video_url="https://youtu.be/dQw4w9WgXcQ", status=StudyMaterial.Status.PUBLISHED,
			)
			material.full_clean()
			material.save()
		self.client.force_login(self.student)
		first_page = self.client.get(reverse("materials:list"))
		self.assertEqual(first_page.context["materials"].paginator.num_pages, 2)
		self.assertEqual(len(first_page.context["materials"]), 12)
		second_page = self.client.get(reverse("materials:list"), {"page": "2"})
		self.assertEqual(len(second_page.context["materials"]), 1)

	def test_student_dashboard_shows_only_recent_published_materials(self):
		published = self.create_pdf_material(title="Dashboard Notes")
		self.create_pdf_material(title="Hidden Dashboard Draft", status=StudyMaterial.Status.DRAFT)
		data = get_student_dashboard_data(self.student)
		self.assertEqual(list(data["recent_materials"]), [published])

	def test_teacher_and_admin_dashboard_statistics_use_material_records(self):
		self.create_pdf_material(title="Published PDF")
		self.create_pdf_material(title="Draft PDF", status=StudyMaterial.Status.DRAFT)
		video = StudyMaterial(
			title="Published Video", description="Video lesson", course=self.course,
			subject=self.subject, semester=self.subject.semester, uploaded_by=self.teacher,
			material_type=StudyMaterial.MaterialType.VIDEO, video_url="https://youtu.be/dQw4w9WgXcQ",
			status=StudyMaterial.Status.PUBLISHED,
		)
		video.full_clean()
		video.save()
		teacher_stats = {item["label"]: item["value"] for item in get_teacher_dashboard_data(self.teacher)["stats"]}
		self.assertEqual(teacher_stats["Total Uploaded Materials"], 3)
		self.assertEqual(teacher_stats["PDFs"], 2)
		self.assertEqual(teacher_stats["Videos"], 1)
		self.assertEqual(teacher_stats["Published Materials"], 2)
		self.assertEqual(teacher_stats["Draft Materials"], 1)
		admin_data = get_admin_dashboard_data()
		admin_stats = {item["label"]: item["value"] for item in admin_data["stats"]}
		self.assertEqual(admin_stats["Total Study Materials"], 3)
		self.assertEqual(admin_stats["PDF Materials"], 2)
		self.assertEqual(admin_stats["Video Lectures"], 1)
		self.assertEqual(len(admin_data["recent_materials"]), 3)

	def test_admin_can_view_material_admin_and_change_status(self):
		material = self.create_pdf_material(status=StudyMaterial.Status.DRAFT)
		self.client.force_login(self.admin_user)
		url = reverse("admin:materials_studymaterial_changelist")
		self.assertEqual(self.client.get(url).status_code, 200)
		self.assertEqual(
			self.client.get(reverse("admin:materials_studymaterial_change", args=(material.pk,))).status_code,
			200,
		)
		admin_instance = admin.site._registry[StudyMaterial]
		self.assertIsInstance(admin_instance, StudyMaterialAdmin)
		response = self.client.post(url, {
			"action": "publish_materials",
			"_selected_action": [material.pk],
			"index": "0",
		})
		self.assertEqual(response.status_code, 302)
		material.refresh_from_db()
		self.assertEqual(material.status, StudyMaterial.Status.PUBLISHED)
from django.test import TestCase

# Create your tests here.
