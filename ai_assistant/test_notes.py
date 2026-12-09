from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pymupdf
from django.core.exceptions import PermissionDenied
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import User
from courses.models import Course, CourseCategory, Enrollment, Subject
from materials.models import StudyMaterial

from .models import AIGeneratedNote, DocumentChunk
from .services.exceptions import AIProviderError, PDFProcessingError
from .services.notes import generate_notes
from .services.prompt_templates import notes_prompt


def make_pdf(text="Course material"):
	document = pymupdf.open()
	page = document.new_page()
	if text:
		page.insert_text((72, 72), text)
	content = document.tobytes()
	document.close()
	return SimpleUploadedFile("course-notes.pdf", content, content_type="application/pdf")


class AINotesTests(TestCase):
	def setUp(self):
		self.storage = TemporaryDirectory()
		self.storage_settings = override_settings(PRIVATE_MEDIA_ROOT=self.storage.name)
		self.storage_settings.enable()
		self.addCleanup(self.storage_settings.disable)
		self.addCleanup(self.storage.cleanup)
		self.student = User.objects.create_user(
			username="notes_student",
			email="notes-student@example.test",
			password="Test-password-93!",
			role=User.Role.STUDENT,
		)
		self.other_student = User.objects.create_user(
			username="notes_other_student",
			email="notes-other@example.test",
			password="Test-password-93!",
			role=User.Role.STUDENT,
		)
		self.teacher = User.objects.create_user(
			username="notes_teacher",
			email="notes-teacher@example.test",
			password="Test-password-93!",
			role=User.Role.TEACHER,
			teacher_status=User.TeacherStatus.APPROVED,
		)
		category = CourseCategory.objects.create(name="Notes Category")
		subject = Subject.objects.create(
			name="Notes Subject",
			subject_code="NOTES101",
			department="CSE",
			semester=1,
		)
		self.course = Course.objects.create(
			title="Notes Course",
			description="Course used to test notes.",
			category=category,
			subject=subject,
			teacher=self.teacher,
			difficulty_level=Course.DifficultyLevel.BEGINNER,
			duration="4 weeks",
			status=Course.Status.PUBLISHED,
		)
		Enrollment.objects.create(student=self.student, course=self.course)
		self.material = self.create_material("Neural networks learn patterns from training data.")
		self.client.force_login(self.student)

	def tearDown(self):
		for material in StudyMaterial.objects.all():
			material.delete()

	def create_material(self, text, *, course=None):
		course = course or self.course
		material = StudyMaterial(
			title="Neural Network Notes",
			description="PDF notes for testing.",
			course=course,
			subject=course.subject,
			semester=course.subject.semester,
			uploaded_by=course.teacher,
			material_type=StudyMaterial.MaterialType.PDF,
			pdf_file=make_pdf(text),
			status=StudyMaterial.Status.PUBLISHED,
		)
		material.save()
		return material

	def ai_service(self, answer="Generated study notes."):
		service = MagicMock()
		service.configuration = SimpleNamespace(provider="gemini", model="test-model")
		service.generate_text.return_value = answer
		return service

	def test_notes_page_requires_student_login_and_renders(self):
		self.client.logout()
		response = self.client.get(reverse("ai_notes:notes"))
		self.assertEqual(response.status_code, 302)
		self.client.force_login(self.student)
		response = self.client.get(reverse("ai_notes:notes"))
		self.assertEqual(response.status_code, 200)
		self.assertContains(response, "AI Notes Generator")
		self.assertContains(response, self.material.title)

	def test_generation_saves_note_and_reuses_indexed_pdf_chunks(self):
		service = self.ai_service()
		with patch("ai_assistant.services.notes.get_ai_service", return_value=service):
			response = self.client.post(
				reverse("ai_notes:notes_generate"),
				{"material_id": self.material.pk, "note_type": "simplified"},
			)
		note = AIGeneratedNote.objects.get(user=self.student)
		self.assertRedirects(response, reverse("ai_notes:notes_detail", args=(note.pk,)))
		self.assertEqual(note.study_material, self.material)
		self.assertEqual(note.provider, "gemini")
		self.assertEqual(note.generated_content, "Generated study notes.")
		self.assertTrue(DocumentChunk.objects.filter(study_material=self.material).exists())
		service.generate_text.assert_called_once()

	def test_large_document_uses_bounded_hierarchical_summarization(self):
		service = self.ai_service()
		service.generate_text.side_effect = ["Intermediate summary.", "Final study notes."]
		with override_settings(AI_RAG_CONTEXT_TOKENS=10):
			with patch("ai_assistant.services.notes.get_ai_service", return_value=service):
				note = generate_notes(self.material, "simplified", self.student)
		self.assertEqual(note.generated_content, "Final study notes.")
		self.assertEqual(service.generate_text.call_count, 2)

	def test_all_note_types_are_supported(self):
		for note_type in AIGeneratedNote.NoteType.values:
			with self.subTest(note_type=note_type):
				service = self.ai_service()
				with patch("ai_assistant.services.notes.get_ai_service", return_value=service):
					note = generate_notes(self.material, note_type, self.student)
				self.assertEqual(note.note_type, note_type)

	def test_note_prompts_have_mode_specific_requirements_and_safe_context(self):
		expectations = {
			"simplified": "simple English",
			"chapter_summary": "do not invent chapters",
			"key_points": "short bullet points",
			"exam_notes": "guaranteed to appear",
		}
		for note_type, expected in expectations.items():
			with self.subTest(note_type=note_type):
				prompt = notes_prompt("Reference only", note_type)
				self.assertIn(expected, prompt.system_instruction)
				self.assertNotIn("Reference only", prompt.system_instruction)
				self.assertIn("Reference only", prompt.user_prompt)

	def test_unenrolled_material_is_rejected_before_provider_use(self):
		course = Course.objects.create(
			title="Other Notes Course",
			description="Private course.",
			category=self.course.category,
			subject=self.course.subject,
			teacher=self.teacher,
			difficulty_level=Course.DifficultyLevel.BEGINNER,
			duration="4 weeks",
			status=Course.Status.PUBLISHED,
		)
		material = self.create_material("Unauthorized text.", course=course)
		with patch("ai_assistant.services.notes.get_ai_service") as provider:
			response = self.client.post(
				reverse("ai_notes:notes_generate"),
				{"material_id": material.pk, "note_type": "simplified"},
			)
		self.assertRedirects(response, reverse("ai_notes:notes"))
		provider.assert_not_called()
		with self.assertRaises(PermissionDenied):
			generate_notes(material, "simplified", self.other_student)

	def test_history_and_detail_only_show_the_owners_notes(self):
		owned = AIGeneratedNote.objects.create(
			user=self.student,
			study_material=self.material,
			note_type="key_points",
			title="My notes",
			generated_content="Private notes",
			provider="gemini",
		)
		other = AIGeneratedNote.objects.create(
			user=self.other_student,
			study_material=self.material,
			note_type="key_points",
			title="Other student's notes",
			generated_content="Other private notes",
			provider="gemini",
		)
		history = self.client.get(reverse("ai_notes:notes_history"))
		self.assertContains(history, owned.title)
		self.assertNotContains(history, other.title)
		self.assertEqual(
			self.client.get(reverse("ai_notes:notes_detail", args=(other.pk,))).status_code,
			404,
		)

	def test_student_dashboard_shows_notes_generator_and_recent_saved_note(self):
		note = AIGeneratedNote.objects.create(
			user=self.student,
			study_material=self.material,
			note_type="simplified",
			title="Recent generated notes",
			generated_content="Notes content",
			provider="gemini",
		)
		response = self.client.get(reverse("student_dashboard"))
		self.assertContains(response, "AI NOTES GENERATOR")
		self.assertContains(response, note.title)
		self.assertContains(
			response,
			reverse("ai_notes:notes_detail", args=(note.pk,)),
		)

	def test_owner_can_delete_note_but_cannot_delete_another_users_note(self):
		owned = AIGeneratedNote.objects.create(
			user=self.student, study_material=self.material, note_type="exam_notes",
			title="Owned", generated_content="Notes", provider="gemini",
		)
		other = AIGeneratedNote.objects.create(
			user=self.other_student, study_material=self.material, note_type="exam_notes",
			title="Not owned", generated_content="Notes", provider="gemini",
		)
		self.assertEqual(
			self.client.post(reverse("ai_notes:notes_delete", args=(other.pk,))).status_code,
			404,
		)
		self.client.post(reverse("ai_notes:notes_delete", args=(owned.pk,)))
		self.assertFalse(AIGeneratedNote.objects.filter(pk=owned.pk).exists())

	def test_blank_pdf_is_reported_without_calling_provider(self):
		blank_material = self.create_material("")
		with patch("ai_assistant.services.notes.get_ai_service") as provider:
			with self.assertRaises(PDFProcessingError) as raised:
				generate_notes(blank_material, "simplified", self.student)
		self.assertEqual(raised.exception.category, "empty_pdf")
		provider.assert_not_called()

	def test_provider_failure_does_not_save_a_note(self):
		service = self.ai_service()
		service.generate_text.side_effect = AIProviderError(
			"The selected provider is unavailable.", category="connection",
		)
		with patch("ai_assistant.services.notes.get_ai_service", return_value=service):
			response = self.client.post(
				reverse("ai_notes:notes_generate"),
				{"material_id": self.material.pk, "note_type": "exam_notes"},
				follow=True,
			)
		self.assertEqual(response.status_code, 200)
		self.assertContains(response, "selected provider is unavailable")
		self.assertFalse(AIGeneratedNote.objects.filter(user=self.student).exists())
