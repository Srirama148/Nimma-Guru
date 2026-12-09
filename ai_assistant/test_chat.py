import os
import uuid
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pymupdf
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.core.cache import cache

from accounts.models import User
from courses.models import Course, CourseCategory, Enrollment, Subject
from materials.models import StudyMaterial

from .models import ChatConversation, ChatMessage, DocumentChunk
from .services.exceptions import AIServiceError, AIProviderError
from .services.retrieval import rank_chunks, retrieve_relevant_chunks


def make_pdf(text):
	document = pymupdf.open()
	page = document.new_page()
	page.insert_text((72, 72), text)
	content = document.tobytes()
	document.close()
	return SimpleUploadedFile("course-notes.pdf", content, content_type="application/pdf")


class AIChatTests(TestCase):
	def setUp(self):
		self.storage = TemporaryDirectory()
		self.storage_settings = override_settings(PRIVATE_MEDIA_ROOT=self.storage.name)
		self.storage_settings.enable()
		self.addCleanup(self.storage_settings.disable)
		self.addCleanup(self.storage.cleanup)
		self.student = User.objects.create_user(
			username="chat_student",
			email="chat-student@example.test",
			password="Safe-Test-Password-123!",
			role=User.Role.STUDENT,
		)
		self.other_student = User.objects.create_user(
			username="chat_other_student",
			email="chat-other@example.test",
			password="Safe-Test-Password-123!",
			role=User.Role.STUDENT,
		)
		self.teacher = User.objects.create_user(
			username="chat_teacher",
			email="chat-teacher@example.test",
			password="Safe-Test-Password-123!",
			role=User.Role.TEACHER,
			teacher_status=User.TeacherStatus.APPROVED,
		)
		self.category = CourseCategory.objects.create(name="Chat Category")
		self.subject = Subject.objects.create(
			name="Chat Subject",
			subject_code="CHAT101",
			department="CSE",
			semester=1,
		)
		self.course = Course.objects.create(
			title="Machine Learning",
			description="An introductory course.",
			category=self.category,
			subject=self.subject,
			teacher=self.teacher,
			difficulty_level=Course.DifficultyLevel.BEGINNER,
			duration="8 weeks",
			status=Course.Status.PUBLISHED,
		)
		Enrollment.objects.create(student=self.student, course=self.course)
		self.material = self.create_material(
			"Machine learning neural networks learn patterns from labeled data.",
		)
		self.client.force_login(self.student)

	def tearDown(self):
		for material in StudyMaterial.objects.all():
			material.delete()

	def create_material(self, text, *, course=None, status=StudyMaterial.Status.PUBLISHED):
		course = course or self.course
		material = StudyMaterial(
			title="Machine Learning Notes",
			description="Introductory PDF notes.",
			course=course,
			subject=course.subject,
			semester=course.subject.semester,
			uploaded_by=course.teacher,
			material_type=StudyMaterial.MaterialType.PDF,
			pdf_file=make_pdf(text),
			status=status,
		)
		material.save()
		return material

	def new_chat_post(self, **overrides):
		data = {
			"question": "How do neural networks learn?",
			"course_id": str(self.course.pk),
			"idempotency_key": str(uuid.uuid4()),
		}
		data.update(overrides)
		return self.client.post(reverse("ai_assistant:new"), data)

	def stub_chat_ai(self, *, answer="Neural networks learn from data."):
		service = MagicMock()
		service.configuration = SimpleNamespace(
			provider="gemini",
			model="configured-test-model",
		)
		service.generate_answer.return_value = answer
		return patch("ai_assistant.services.chat.get_ai_service", return_value=service), service

	def test_chat_page_requires_authentication_and_renders(self):
		self.client.logout()
		response = self.client.get(reverse("ai_assistant:chat"))
		self.assertEqual(response.status_code, 302)
		self.client.force_login(self.student)
		response = self.client.get(reverse("ai_assistant:chat"))
		self.assertEqual(response.status_code, 200)
		self.assertContains(response, "What would you like to understand?")

	def test_course_question_creates_persistent_conversation_message_and_sources(self):
		patcher, service = self.stub_chat_ai()
		with patcher:
			response = self.new_chat_post()
		conversation = ChatConversation.objects.get(user=self.student)
		self.assertRedirects(response, reverse("ai_assistant:conversation", args=(conversation.pk,)))
		self.assertEqual(conversation.course, self.course)
		self.assertEqual(conversation.title, "How do neural networks learn")
		self.assertEqual(conversation.messages.count(), 2)
		answer = conversation.messages.get(role=ChatMessage.Role.ASSISTANT)
		self.assertEqual(answer.content, "Neural networks learn from data.")
		self.assertEqual(answer.provider, "gemini")
		self.assertEqual(answer.model_name, "configured-test-model")
		self.assertEqual(answer.sources.count(), 1)
		source = answer.sources.get()
		self.assertEqual(source.study_material, self.material)
		self.assertEqual(source.page_number, 1)
		self.assertIn("neural networks", source.excerpt.lower())
		self.assertEqual(DocumentChunk.objects.filter(study_material=self.material).count(), 1)
		service.generate_answer.assert_called_once()

	def test_question_uses_selected_authorized_pdf_as_conversation_scope(self):
		patcher, _ = self.stub_chat_ai()
		with patcher:
			self.new_chat_post(material_id=str(self.material.pk))
		conversation = ChatConversation.objects.get(user=self.student)
		self.assertEqual(conversation.study_material, self.material)
		self.assertTrue(conversation.material_scope_selected)

	def test_empty_and_too_long_questions_are_rejected(self):
		response = self.new_chat_post(question=" ")
		self.assertEqual(ChatConversation.objects.count(), 0)
		self.assertRedirects(
			response,
			f"{reverse('ai_assistant:new')}?course_id={self.course.pk}",
		)
		with override_settings(AI_CHAT_MAX_QUESTION_LENGTH=8):
			response = self.new_chat_post(question="This is too long")
		self.assertEqual(ChatConversation.objects.count(), 0)
		self.assertRedirects(
			response,
			f"{reverse('ai_assistant:new')}?course_id={self.course.pk}",
		)

	def test_empty_input_is_rejected_when_chat_is_selected(self):
		response = self.client.post(
			reverse("ai_assistant:new"),
			{
				"course_id": self.course.pk,
				"question": "",
				"idempotency_key": str(uuid.uuid4()),
			},
		)
		self.assertRedirects(response, f"{reverse('ai_assistant:new')}?course_id={self.course.pk}")

	def test_unenrolled_student_cannot_select_course_or_pdf(self):
		self.client.force_login(self.other_student)
		with patch("ai_assistant.services.chat.get_ai_service") as provider:
			response = self.client.post(
				reverse("ai_assistant:new"),
				{
					"course_id": self.course.pk,
					"material_id": self.material.pk,
					"question": "How does this work?",
					"idempotency_key": str(uuid.uuid4()),
				},
			)
		self.assertEqual(response.status_code, 302)
		self.assertEqual(ChatConversation.objects.count(), 0)
		provider.assert_not_called()

	def test_draft_material_is_never_retrieved_for_chat(self):
		draft = self.create_material(
			"Private draft neural network content.",
			status=StudyMaterial.Status.DRAFT,
		)
		with self.assertRaises(AIServiceError):
			retrieve_relevant_chunks(
				self.student, self.course.pk, "neural network", material_id=draft.pk,
			)
		self.assertEqual(DocumentChunk.objects.filter(study_material=draft).count(), 0)

	def test_retrieval_ranks_relevant_chunks_and_returns_page_metadata(self):
		chunks = retrieve_relevant_chunks(self.student, self.course.pk, "neural networks learn")
		self.assertTrue(chunks)
		self.assertEqual(chunks[0].study_material, self.material)
		self.assertEqual(chunks[0].page_number, 1)
		self.assertIn("neural networks", chunks[0].text.lower())

	def test_material_index_is_reused_and_rebuilt_after_pdf_replacement(self):
		first = retrieve_relevant_chunks(self.student, self.course.pk, "neural networks")
		chunk_pk = first[0].pk
		retrieve_relevant_chunks(self.student, self.course.pk, "neural networks")
		self.assertEqual(DocumentChunk.objects.filter(study_material=self.material).count(), 1)
		self.assertTrue(DocumentChunk.objects.filter(pk=chunk_pk).exists())

		self.material.pdf_file = make_pdf("Decision trees split examples using feature values.")
		self.material.save()
		self.assertFalse(DocumentChunk.objects.filter(study_material=self.material).exists())
		retrieved = retrieve_relevant_chunks(self.student, self.course.pk, "decision trees")
		self.assertIn("decision trees", retrieved[0].text.lower())

	def test_unpublished_material_is_removed_from_the_index(self):
		retrieve_relevant_chunks(self.student, self.course.pk, "neural networks")
		self.material.status = StudyMaterial.Status.DRAFT
		self.material.save()
		self.assertFalse(DocumentChunk.objects.filter(study_material=self.material).exists())
		with self.assertRaises(AIServiceError):
			retrieve_relevant_chunks(self.student, self.course.pk, "neural networks")

	def test_provider_failure_shows_safe_message_without_fabricating_answer(self):
		patcher, service = self.stub_chat_ai()
		service.generate_answer.side_effect = AIProviderError(
			"AI service is unavailable.", category="connection",
		)
		with patcher:
			response = self.client.post(
				reverse("ai_assistant:new"),
				{
					"course_id": self.course.pk,
					"question": "How do neural networks learn?",
					"idempotency_key": str(uuid.uuid4()),
				},
				follow=True,
			)
		conversation = ChatConversation.objects.get(user=self.student)
		self.assertRedirects(response, reverse("ai_assistant:conversation", args=(conversation.pk,)))
		self.assertEqual(conversation.messages.count(), 1)
		self.assertEqual(conversation.messages.get().role, ChatMessage.Role.USER)
		self.assertContains(response, "AI service is unavailable.")

	def test_empty_ai_response_is_rejected(self):
		patcher, _ = self.stub_chat_ai(answer="")
		with patcher:
			self.new_chat_post()
		conversation = ChatConversation.objects.get(user=self.student)
		self.assertEqual(conversation.messages.count(), 1)
		self.assertFalse(conversation.messages.filter(role=ChatMessage.Role.ASSISTANT).exists())

	def test_duplicate_submission_key_does_not_generate_twice(self):
		key = str(uuid.uuid4())
		patcher, service = self.stub_chat_ai()
		with patcher:
			first = self.new_chat_post(idempotency_key=key)
			second = self.new_chat_post(idempotency_key=key)
		self.assertEqual(ChatConversation.objects.filter(user=self.student).count(), 1)
		self.assertEqual(service.generate_answer.call_count, 1)
		self.assertEqual(first.url, second.url)

	def test_follow_up_uses_recent_history_and_pinned_course(self):
		patcher, service = self.stub_chat_ai()
		with patcher:
			self.new_chat_post()
			conversation = ChatConversation.objects.get(user=self.student)
			self.client.post(
				reverse("ai_assistant:send", args=(conversation.pk,)),
				{
					"question": "Explain neural network layers.",
					"idempotency_key": str(uuid.uuid4()),
				},
			)
		self.assertEqual(conversation.messages.count(), 4)
		second_question = service.generate_answer.call_args_list[1].args[0]
		self.assertIn("How do neural networks learn?", second_question)
		self.assertIn("Neural networks learn from data.", second_question)
		self.assertIn("Explain neural network layers.", second_question)

	def test_conversation_detail_and_delete_are_owner_only(self):
		conversation = ChatConversation.objects.create(
			user=self.student, title="Private", course=self.course,
		)
		self.client.force_login(self.other_student)
		self.assertEqual(
			self.client.get(reverse("ai_assistant:conversation", args=(conversation.pk,))).status_code,
			404,
		)
		self.assertEqual(
			self.client.post(reverse("ai_assistant:delete", args=(conversation.pk,))).status_code,
			404,
		)
		self.assertTrue(ChatConversation.objects.filter(pk=conversation.pk).exists())

	def test_conversation_deletion_requires_post_and_deletes_only_owner_chat(self):
		conversation = ChatConversation.objects.create(
			user=self.student, title="Private", course=self.course,
		)
		self.assertEqual(
			self.client.get(reverse("ai_assistant:delete", args=(conversation.pk,))).status_code,
			405,
		)
		self.client.post(reverse("ai_assistant:delete", args=(conversation.pk,)))
		self.assertFalse(ChatConversation.objects.filter(pk=conversation.pk).exists())

	def test_chat_history_search_and_dashboard_only_show_own_conversations(self):
		mine = ChatConversation.objects.create(
			user=self.student, title="Neural networks", course=self.course,
		)
		ChatConversation.objects.create(
			user=self.other_student, title="Private other chat", course=self.course,
		)
		response = self.client.get(reverse("ai_assistant:history"), {"q": "neural"})
		self.assertEqual(list(response.context["page_obj"]), [mine])
		dashboard = self.client.get(reverse("student_dashboard"))
		self.assertEqual(list(dashboard.context["recent_conversations"]), [mine])
		self.assertContains(dashboard, "Nimma Guru AI Assistant")
		self.assertContains(dashboard, reverse("ai_assistant:new"))
		self.assertNotContains(dashboard, "Private other chat")

	def test_teacher_cannot_access_student_conversation(self):
		conversation = ChatConversation.objects.create(
			user=self.student, title="Student chat", course=self.course,
		)
		self.client.force_login(self.teacher)
		self.assertEqual(
			self.client.get(reverse("ai_assistant:conversation", args=(conversation.pk,))).status_code,
			404,
		)

	def test_material_scope_does_not_expand_if_selected_pdf_is_deleted(self):
		conversation = ChatConversation.objects.create(
			user=self.student,
			title="Scoped",
			course=self.course,
			study_material=self.material,
			material_scope_selected=True,
		)
		self.material.delete()
		self.assertIsNone(ChatConversation.objects.get(pk=conversation.pk).study_material_id)
		self.assertEqual(
			self.client.get(reverse("ai_assistant:conversation", args=(conversation.pk,))).status_code,
			403,
		)

	def test_csrf_is_required_for_question_submission(self):
		csrf_client = Client(enforce_csrf_checks=True)
		csrf_client.force_login(self.student)
		response = csrf_client.post(
			reverse("ai_assistant:new"),
			{
				"course_id": self.course.pk,
				"question": "How do neural networks learn?",
				"idempotency_key": str(uuid.uuid4()),
			},
		)
		self.assertEqual(response.status_code, 403)
		self.assertEqual(ChatConversation.objects.count(), 0)


class RetrievalRankingTests(TestCase):
	def test_rank_chunks_orders_stronger_term_overlap_first(self):
		relevant = SimpleNamespace(
			text="neural networks learn from data using neural layers",
			study_material_id=1,
			page_number=2,
			chunk_index=0,
		)
		unrelated = SimpleNamespace(
			text="database tables store structured records",
			study_material_id=1,
			page_number=1,
			chunk_index=0,
		)
		ranked = rank_chunks("how do neural networks learn", [unrelated, relevant])
		self.assertEqual(ranked[0][1], relevant)


class AIStatusAccessTests(TestCase):
	def test_ai_status_is_restricted_to_authorized_administrators(self):
		student = User.objects.create_user(
			username="status_student",
			password="Safe-Test-Password-123!",
			role=User.Role.STUDENT,
		)
		client = Client()
		client.force_login(student)
		self.assertEqual(client.get(reverse("ai_status")).status_code, 403)

	@patch("ai_assistant.views.AIConfiguration.from_environment")
	@patch("ai_assistant.views.AIService")
	def test_ai_status_hides_credentials_and_allows_admin_diagnostic(
		self, service_class, configuration_factory,
	):
		admin = User.objects.create_superuser(
			username="status_admin",
			email="status-admin@example.test",
			password="Safe-Test-Password-123!",
		)
		client = Client()
		client.force_login(admin)
		configuration = SimpleNamespace(
			provider="gemini",
			model="configured-model",
		)
		configuration_factory.return_value = configuration
		service = service_class.return_value
		service.check_connection.return_value = {"display_name": "Configured model"}
		service.generate_text.return_value = "Confirmed."
		cache.delete("ai_assistant:last_diagnostic")
		with patch.dict(
			os.environ,
			{"GEMINI_API_KEY": "do-not-display", "GEMINI_MODEL": "configured-model"},
			clear=False,
		):
			response = client.get(reverse("ai_status"))
			self.assertEqual(response.status_code, 200)
			self.assertNotContains(response, "do-not-display")
			response = client.post(reverse("ai_status"))
		self.assertRedirects(response, reverse("ai_status"))
		self.assertEqual(cache.get("ai_assistant:last_diagnostic")["status"], "PASS")
		service.check_connection.assert_called_once()
		service.generate_text.assert_called_once()