from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pymupdf
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import User
from courses.models import Course, CourseCategory, Enrollment, Subject
from materials.models import StudyMaterial

from .models import ExtractedQuestion, GeneratedAnswer, QuestionPaper
from .services.exceptions import AIProviderError, AIServiceError
from .services.question_papers import extract_questions_from_pdf, parse_numbered_questions


def pdf_file(text, name="questions.pdf"):
	document = pymupdf.open()
	document.new_page().insert_text((72, 72), text)
	content = document.tobytes()
	document.close()
	return SimpleUploadedFile(name, content, content_type="application/pdf")


class QuestionPaperTests(TestCase):
	def setUp(self):
		self.temp_storage = TemporaryDirectory()
		self.settings_override = override_settings(PRIVATE_MEDIA_ROOT=self.temp_storage.name)
		self.settings_override.enable()
		self.addCleanup(self.settings_override.disable)
		self.addCleanup(self.temp_storage.cleanup)
		self.student = User.objects.create_user(
			username="paper_student", email="paper-student@example.test",
			password="test-password", role=User.Role.STUDENT,
		)
		self.other_student = User.objects.create_user(
			username="paper_other", email="paper-other@example.test",
			password="test-password", role=User.Role.STUDENT,
		)
		self.teacher = User.objects.create_user(
			username="paper_teacher", email="paper-teacher@example.test",
			password="test-password", role=User.Role.TEACHER,
			teacher_status=User.TeacherStatus.APPROVED,
		)
		category = CourseCategory.objects.create(name="Question Paper Tests")
		subject = Subject.objects.create(
			name="Question Paper Subject", subject_code="QPS101",
			department="CSE", semester=1,
		)
		self.course = Course.objects.create(
			title="Question Paper Course", description="Test course",
			category=category, subject=subject, teacher=self.teacher,
			difficulty_level=Course.DifficultyLevel.BEGINNER, duration="4 weeks",
			status=Course.Status.PUBLISHED,
		)
		Enrollment.objects.create(student=self.student, course=self.course)
		self.client.force_login(self.student)

	def create_paper(self, user=None, content="Q1. Define a database.\nQ2 (5 Marks): Explain records."):
		user = user or self.student
		response = self.client.post(reverse("question_papers:upload"), {
			"course_id": self.course.pk,
			"subject_id": self.course.subject_id,
			"title": "Test Paper",
			"pdf_file": pdf_file(content),
		})
		self.assertEqual(response.status_code, 302)
		return QuestionPaper.objects.get(student=user, title="Test Paper")

	def make_material(self):
		document = pymupdf.open()
		document.new_page().insert_text((72, 72), "A database stores information as records.")
		content = document.tobytes()
		document.close()
		material = StudyMaterial(
			title="Database notes", description="Reference",
			course=self.course, subject=self.course.subject, semester=1,
			uploaded_by=self.teacher, material_type=StudyMaterial.MaterialType.PDF,
			pdf_file=SimpleUploadedFile("notes.pdf", content, content_type="application/pdf"),
			status=StudyMaterial.Status.PUBLISHED,
		)
		material.save()
		self.addCleanup(material.delete)
		return material

	def test_upload_extracts_questions_and_keeps_file_private(self):
		paper = self.create_paper()
		self.assertEqual(paper.questions.count(), 2)
		self.assertEqual(paper.extraction_status, QuestionPaper.ExtractionStatus.EXTRACTED)
		self.assertFalse(paper.pdf_file.url if paper.pdf_file.storage.base_url else "")
		self.assertNotIn("media", paper.pdf_file.name)

	def test_invalid_pdf_rejected(self):
		response = self.client.post(reverse("question_papers:upload"), {
			"course_id": self.course.pk, "subject_id": self.course.subject_id, "title": "Bad",
			"pdf_file": SimpleUploadedFile("fake.pdf", b"not a PDF"),
		})
		self.assertEqual(response.status_code, 302)
		self.assertFalse(QuestionPaper.objects.exists())

	def test_oversized_pdf_rejected(self):
		with override_settings(QUESTION_PAPER_MAX_SIZE=10):
			response = self.client.post(reverse("question_papers:upload"), {
				"course_id": self.course.pk, "subject_id": self.course.subject_id, "title": "Large",
				"pdf_file": pdf_file("A sufficiently long PDF."),
			})
		self.assertEqual(response.status_code, 302)
		self.assertFalse(QuestionPaper.objects.exists())

	def test_scanned_or_empty_pdf_text_is_rejected(self):
		document = pymupdf.open()
		document.new_page()
		content = document.tobytes()
		document.close()
		with self.assertRaisesRegex(AIServiceError, "No selectable text was detected"):
			extract_questions_from_pdf(content)

	def test_numbered_question_parser_preserves_multiline_and_marks(self):
		questions = parse_numbered_questions([(
			2,
			"Q1. Define IoT.\nDescribe its uses.\n\n"
			"2(a). What is Machine Learning?\nQ3 (10 Marks): Explain cloud computing.",
		)])
		self.assertEqual(len(questions), 3)
		self.assertEqual(questions[0]["question_text"], "Define IoT.\nDescribe its uses.")
		self.assertEqual(questions[0]["page_number"], 2)
		self.assertEqual(questions[1]["question_number"], "2(a)")
		self.assertEqual(questions[2]["marks"], 10)

	def test_manual_question_correction(self):
		paper = self.create_paper()
		question = paper.questions.first()
		response = self.client.post(reverse("question_papers:questions", args=(paper.pk,)), {
			"action": "edit", "question_id": question.pk,
			"question_number": "1(a)", "question_text": "Corrected question?", "marks": "2",
		})
		self.assertEqual(response.status_code, 302)
		question.refresh_from_db()
		self.assertEqual(question.question_number, "1(a)")
		self.assertEqual(question.question_text, "Corrected question?")

	def test_all_answer_modes_save_mocked_answers(self):
		paper = self.create_paper()
		self.make_material()
		chunk = SimpleNamespace(
			study_material=SimpleNamespace(title="Database notes"),
			page_number=1, text="A database stores information as records.",
		)
		service = MagicMock()
		service.configuration = SimpleNamespace(
			provider="gemini", model="test-model", max_output_tokens=2048,
		)
		service.generate_text.return_value = "A database stores information in records."
		with patch("ai_assistant.services.question_papers.retrieve_relevant_chunks", return_value=[chunk]), \
				patch("ai_assistant.services.question_papers.get_ai_service", return_value=service):
			for answer_type in GeneratedAnswer.AnswerType.values:
				response = self.client.post(
					reverse("question_papers:generate", args=(paper.pk,)),
					{"answer_type": answer_type},
				)
				self.assertEqual(response.status_code, 302)
		self.assertEqual(GeneratedAnswer.objects.filter(student=self.student).count(), 6)
		self.assertTrue(GeneratedAnswer.objects.filter(source_references__0__page_start=1).exists())

	def test_provider_failure_is_reported_without_saving_answer(self):
		paper = self.create_paper()
		self.make_material()
		chunk = SimpleNamespace(
			study_material=SimpleNamespace(title="Database notes"),
			page_number=1, text="A database stores information as records.",
		)
		service = MagicMock()
		service.configuration = SimpleNamespace(
			provider="gemini", model="test-model", max_output_tokens=2048,
		)
		service.generate_text.side_effect = AIProviderError("Provider unavailable.")
		with patch("ai_assistant.services.question_papers.retrieve_relevant_chunks", return_value=[chunk]), \
				patch("ai_assistant.services.question_papers.get_ai_service", return_value=service):
			response = self.client.post(
				reverse("question_papers:generate", args=(paper.pk,)),
				{"answer_type": GeneratedAnswer.AnswerType.SHORT},
				follow=True,
			)
		self.assertContains(response, "Provider unavailable.")
		self.assertFalse(GeneratedAnswer.objects.filter(student=self.student).exists())

	def test_history_dashboard_and_other_owner_access(self):
		paper = self.create_paper()
		history = self.client.get(reverse("question_papers:history"))
		self.assertContains(history, "Test Paper")
		self.assertEqual(
			self.client.get(reverse("question_papers:questions", args=(paper.pk,))).status_code,
			200,
		)
		self.assertEqual(
			self.client.get(reverse("question_papers:answers", args=(paper.pk,))).status_code,
			200,
		)
		self.assertEqual(
			self.client.get(reverse("student_dashboard")).status_code,
			200,
		)
		other_paper = QuestionPaper.objects.create(
			student=self.other_student, course=self.course, subject=self.course.subject,
			title="Private", pdf_file=pdf_file("Q1. Secret question."),
		)
		self.assertEqual(
			self.client.get(reverse("question_papers:questions", args=(other_paper.pk,))).status_code,
			404,
		)
		self.assertEqual(
			self.client.get(reverse("question_papers:answers", args=(other_paper.pk,))).status_code,
			404,
		)
		other_paper.delete()
