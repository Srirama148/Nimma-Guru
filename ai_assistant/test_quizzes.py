import json
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pymupdf
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import User
from courses.models import Course, CourseCategory, Enrollment, Subject
from materials.models import StudyMaterial

from .models import AIQuiz, AIQuizAnswer, AIQuizAttempt
from .services.exceptions import AIProviderError
from .services.quizzes import generate_quiz


def make_pdf(text):
	document = pymupdf.open()
	page = document.new_page()
	page.insert_text((72, 72), text)
	content = document.tobytes()
	document.close()
	return SimpleUploadedFile("quiz.pdf", content, content_type="application/pdf")


class AIQuizTests(TestCase):
	def setUp(self):
		self.storage = TemporaryDirectory()
		self.storage_settings = override_settings(PRIVATE_MEDIA_ROOT=self.storage.name)
		self.storage_settings.enable()
		self.addCleanup(self.storage_settings.disable)
		self.addCleanup(self.storage.cleanup)
		self.student = User.objects.create_user(
			username="quiz_student", email="quiz-student@example.test",
			password="Quiz-Test-Password-2026!", role=User.Role.STUDENT,
		)
		self.other_student = User.objects.create_user(
			username="quiz_other", email="quiz-other@example.test",
			password="Quiz-Test-Password-2026!", role=User.Role.STUDENT,
		)
		self.teacher = User.objects.create_user(
			username="quiz_teacher", email="quiz-teacher@example.test",
			password="Quiz-Test-Password-2026!", role=User.Role.TEACHER,
			teacher_status=User.TeacherStatus.APPROVED,
		)
		category = CourseCategory.objects.create(name="AI Quiz Category")
		subject = Subject.objects.create(
			name="AI Quiz Subject", subject_code="AIQ101",
			department="CSE", semester=1,
		)
		self.course = Course.objects.create(
			title="AI Quiz Course", description="Course for quiz tests.",
			category=category, subject=subject, teacher=self.teacher,
			difficulty_level=Course.DifficultyLevel.BEGINNER,
			duration="4 weeks", status=Course.Status.PUBLISHED,
		)
		Enrollment.objects.create(student=self.student, course=self.course)
		self.material = self.make_material(self.course)
		self.client.force_login(self.student)

	def tearDown(self):
		for material in StudyMaterial.objects.all():
			material.delete()

	def make_material(self, course):
		material = StudyMaterial(
			title="AI Quiz Material", description="PDF for AI quiz tests.",
			course=course, subject=course.subject, semester=course.subject.semester,
			uploaded_by=course.teacher, material_type=StudyMaterial.MaterialType.PDF,
			pdf_file=make_pdf("Databases organize information. A database stores records and queries retrieve data."),
			status=StudyMaterial.Status.PUBLISHED,
		)
		material.save()
		return material

	def questions_json(self, count=5):
		return json.dumps({"questions": [
			{
				"question": f"What does a database do, question {index}?",
				"options": {
					"A": f"Stores records {index}",
					"B": f"Deletes all records {index}",
					"C": f"Displays only images {index}",
					"D": f"Compiles programs {index}",
				},
				"correct_answer": "A",
				"explanation": f"SECRET_EXPLANATION_{index}",
			}
			for index in range(count)
		]})

	def mock_service(self, response=None):
		service = MagicMock()
		service.configuration = SimpleNamespace(provider="gemini", model="test")
		service.generate_text.return_value = response or self.questions_json()
		return service

	def create_quiz(self, count=5):
		service = self.mock_service(self.questions_json(count))
		with patch("ai_assistant.services.quizzes.get_ai_service", return_value=service):
			return generate_quiz(self.material, "easy", count, self.student)

	def test_generator_requires_student_login_and_lists_authorized_course(self):
		self.client.logout()
		self.assertEqual(self.client.get(reverse("ai_quiz:generator")).status_code, 302)
		self.client.force_login(self.student)
		response = self.client.get(reverse("ai_quiz:generator"))
		self.assertEqual(response.status_code, 200)
		self.assertContains(response, "AI Quiz Generator")
		self.assertContains(response, self.course.title)
		self.assertContains(response, self.material.title)

	def test_generation_saves_valid_questions_for_each_difficulty(self):
		for difficulty in ("easy", "medium", "hard"):
			with self.subTest(difficulty=difficulty):
				service = self.mock_service(self.questions_json())
				with patch("ai_assistant.services.quizzes.get_ai_service", return_value=service):
					quiz = generate_quiz(self.material, difficulty, 5, self.student)
				self.assertEqual(quiz.difficulty, difficulty)
				self.assertEqual(quiz.questions.count(), 5)
				self.assertEqual(quiz.questions.first().correct_answer, "A")

	def test_only_supported_question_counts_are_accepted(self):
		service = self.mock_service()
		with patch("ai_assistant.services.quizzes.get_ai_service", return_value=service):
			response = self.client.post(reverse("ai_quiz:generate"), {
				"material_id": self.material.pk, "difficulty": "easy",
				"number_of_questions": "6",
			})
		self.assertRedirects(response, reverse("ai_quiz:generator"))
		service.generate_text.assert_not_called()
		self.assertFalse(AIQuiz.objects.exists())

	def test_supported_question_counts_generate_the_requested_total(self):
		for count in (5, 10, 15, 20):
			with self.subTest(count=count):
				service = self.mock_service(self.questions_json(count))
				with patch("ai_assistant.services.quizzes.get_ai_service", return_value=service):
					quiz = generate_quiz(self.material, "medium", count, self.student)
				self.assertEqual(quiz.total_questions, count)
				self.assertEqual(quiz.questions.count(), count)

	def test_invalid_json_gets_one_retry_then_explicit_error(self):
		service = self.mock_service()
		service.generate_text.side_effect = ("not JSON", "still not JSON")
		with patch("ai_assistant.services.quizzes.get_ai_service", return_value=service):
			response = self.client.post(reverse("ai_quiz:generate"), {
				"material_id": self.material.pk, "difficulty": "easy",
				"number_of_questions": "5",
			}, follow=True)
		self.assertContains(response, "not valid quiz data")
		self.assertEqual(service.generate_text.call_count, 2)
		self.assertFalse(AIQuiz.objects.exists())

	def test_markdown_wrapped_json_with_leading_text_is_accepted(self):
		wrapped = "Here is the quiz:\n```json\n" + self.questions_json() + "\n```"
		service = self.mock_service(wrapped)
		with patch("ai_assistant.services.quizzes.get_ai_service", return_value=service):
			quiz = generate_quiz(self.material, "easy", 5, self.student)
		self.assertEqual(quiz.questions.count(), 5)
		self.assertEqual(quiz.total_questions, 5)

	def test_unauthorized_material_is_rejected_before_provider_call(self):
		other_course = Course.objects.create(
			title="Other AI Quiz Course", description="Not enrolled.",
			category=self.course.category, subject=self.course.subject,
			teacher=self.teacher, difficulty_level=Course.DifficultyLevel.BEGINNER,
			duration="4 weeks", status=Course.Status.PUBLISHED,
		)
		material = self.make_material(other_course)
		with patch("ai_assistant.services.quizzes.get_ai_service") as provider:
			response = self.client.post(reverse("ai_quiz:generate"), {
				"material_id": material.pk, "difficulty": "easy",
				"number_of_questions": "5",
			})
		self.assertRedirects(response, reverse("ai_quiz:generator"))
		provider.assert_not_called()

	def test_provider_failure_does_not_create_quiz(self):
		service = self.mock_service()
		service.generate_text.side_effect = AIProviderError(
			"Selected provider is unavailable.", category="connection",
		)
		with patch("ai_assistant.services.quizzes.get_ai_service", return_value=service):
			response = self.client.post(reverse("ai_quiz:generate"), {
				"material_id": self.material.pk, "difficulty": "medium",
				"number_of_questions": "5",
			}, follow=True)
		self.assertContains(response, "Selected provider is unavailable")
		self.assertFalse(AIQuiz.objects.exists())

	def test_attempt_page_does_not_expose_correct_answer_or_explanation(self):
		quiz = self.create_quiz()
		response = self.client.get(reverse("ai_quiz:attempt", args=(quiz.pk,)))
		self.assertEqual(response.status_code, 200)
		self.assertNotContains(response, "SECRET_EXPLANATION")
		self.assertNotContains(response, 'name="correct_answer"')

	def test_submission_scores_answers_and_counts_unanswered(self):
		quiz = self.create_quiz()
		questions = list(quiz.questions.all())
		key = uuid4()
		response = self.client.post(reverse("ai_quiz:submit", args=(quiz.pk,)), {
			"submission_key": str(key),
			f"answer_{questions[0].pk}": "A",
			f"answer_{questions[1].pk}": "B",
		})
		attempt = AIQuizAttempt.objects.get(quiz=quiz)
		self.assertRedirects(response, reverse("ai_quiz:result", args=(attempt.pk,)))
		self.assertEqual(attempt.score, 1)
		self.assertEqual(attempt.correct_answers, 1)
		self.assertEqual(attempt.incorrect_answers, 1)
		self.assertEqual(attempt.unanswered_answers, 3)
		self.assertEqual(float(attempt.percentage), 20.0)
		self.assertEqual(AIQuizAnswer.objects.filter(attempt=attempt).count(), 5)

	def test_duplicate_submission_key_creates_only_one_attempt(self):
		quiz = self.create_quiz()
		key = str(uuid4())
		url = reverse("ai_quiz:submit", args=(quiz.pk,))
		self.client.post(url, {"submission_key": key})
		first_attempt = AIQuizAttempt.objects.get(quiz=quiz)
		response = self.client.post(url, {"submission_key": key})
		self.assertRedirects(response, reverse("ai_quiz:result", args=(first_attempt.pk,)))
		self.assertEqual(AIQuizAttempt.objects.filter(quiz=quiz).count(), 1)

	def test_history_and_result_are_owner_scoped(self):
		quiz = self.create_quiz()
		attempt = AIQuizAttempt.objects.create(
			quiz=quiz, student=self.student, score=0, percentage=0,
			total_questions=5, correct_answers=0, incorrect_answers=0,
			submission_key=uuid4(),
		)
		self.client.force_login(self.other_student)
		self.assertEqual(self.client.get(reverse("ai_quiz:result", args=(attempt.pk,))).status_code, 404)
		self.assertEqual(self.client.get(reverse("ai_quiz:attempt", args=(quiz.pk,))).status_code, 404)
		response = self.client.get(reverse("ai_quiz:history"))
		self.assertNotContains(response, quiz.title)

	def test_history_and_result_display_attempt_data(self):
		quiz = self.create_quiz()
		questions = list(quiz.questions.all())
		submit = {"submission_key": str(uuid4())}
		for question in questions:
			submit[f"answer_{question.pk}"] = "A"
		self.client.post(reverse("ai_quiz:submit", args=(quiz.pk,)), submit)
		attempt = AIQuizAttempt.objects.get(quiz=quiz)
		history = self.client.get(reverse("ai_quiz:history"))
		self.assertContains(history, quiz.title)
		result = self.client.get(reverse("ai_quiz:result", args=(attempt.pk,)))
		self.assertContains(result, "100.00%")
		self.assertContains(result, "SECRET_EXPLANATION_0")

	def test_student_dashboard_has_quiz_links_stats_and_recent_attempts(self):
		quiz = self.create_quiz()
		attempt = AIQuizAttempt.objects.create(
			quiz=quiz, student=self.student, score=3, percentage=60,
			total_questions=5, correct_answers=3, incorrect_answers=2,
			submission_key=uuid4(),
		)
		response = self.client.get(reverse("student_dashboard"))
		self.assertContains(response, "AI QUIZ GENERATOR")
		self.assertContains(response, "MY QUIZ HISTORY")
		self.assertContains(response, "Total Quiz Attempts")
		self.assertContains(response, "60.0%")
		self.assertContains(response, reverse("ai_quiz:result", args=(attempt.pk,)))
