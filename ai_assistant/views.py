import uuid
import os
from datetime import timedelta

from django.conf import settings
from django.core.cache import cache
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import IntegrityError, models, transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.http import urlencode
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.decorators import has_admin_access, role_required
from accounts.models import User
from courses.models import Course
from materials.models import StudyMaterial

from .models import (
	AIQuiz,
	AIQuizAnswer,
	AIQuizAttempt,
	AIQuizQuestion,
	AIGeneratedNote,
	ChatConversation,
	ChatMessage,
	ExtractedQuestion,
	GeneratedAnswer,
	QuestionPaper,
)
from .services.chat import answer_chat_question
from .services.exceptions import AIServiceError
from .services.ai_service import AIService
from .services.configuration import AIConfiguration
from .services.notes import generate_notes
from .services.quizzes import DIFFICULTIES, QUESTION_COUNTS, generate_quiz, valid_submission_key
from .services.retrieval import authorized_pdf_materials, permitted_courses
from .services.question_papers import extract_questions_from_pdf, generate_question_answer


def _conversation_for_user(user, conversation_id):
	return get_object_or_404(
		ChatConversation.objects.select_related("course", "study_material"),
		pk=conversation_id,
		user=user,
	)


def _sidebar_conversations(user, search=""):
	conversations = ChatConversation.objects.filter(user=user).order_by("-updated_at", "-pk")
	if search:
		conversations = conversations.filter(title__icontains=search)
	return conversations[:12]


def _chat_context(user, *, conversation=None, selected_course=None, search=""):
	courses = permitted_courses(user).select_related("subject").order_by("title")
	selected_course_obj = None
	materials = StudyMaterial.objects.none()
	if conversation:
		if not conversation.course_id or not courses.filter(pk=conversation.course_id).exists():
			raise PermissionDenied
		selected_course_obj = conversation.course
		if conversation.study_material_id:
			materials = authorized_pdf_materials(user, conversation.course_id).filter(
				pk=conversation.study_material_id,
			)
			if not materials.exists():
				raise PermissionDenied
		elif conversation.material_scope_selected:
			raise PermissionDenied
	elif selected_course:
		selected_course_obj = courses.filter(pk=selected_course).first()
		if selected_course_obj:
			materials = authorized_pdf_materials(user, selected_course_obj.pk)
	messages_qs = (
		conversation.messages.prefetch_related(
			"sources__study_material",
		).order_by("created_at", "pk")
		if conversation else ()
	)
	return {
		"conversation": conversation,
		"chat_messages": messages_qs,
		"courses": courses,
		"selected_course": selected_course_obj,
		"materials": materials,
		"conversations": _sidebar_conversations(user, search),
		"conversation_search": search,
		"question_max_length": settings.AI_CHAT_MAX_QUESTION_LENGTH,
		"idempotency_key": uuid.uuid4(),
		"dashboard_route": _dashboard_route(user),
	}


@login_required
def chat_home(request):
	if request.method == "POST":
		return _send_question(request)
	course_id = request.GET.get("course_id", "")
	return render(
		request,
		"ai_assistant/chat.html",
		_chat_context(request.user, selected_course=course_id),
	)


@login_required
def new_chat(request):
	if request.method == "POST":
		return _send_question(request)
	course_id = request.GET.get("course_id", "")
	return render(
		request,
		"ai_assistant/chat.html",
		_chat_context(request.user, selected_course=course_id),
	)


@login_required
def conversation_detail(request, conversation_id):
	conversation = _conversation_for_user(request.user, conversation_id)
	return render(
		request,
		"ai_assistant/chat.html",
		_chat_context(
			request.user,
			conversation=conversation,
			search=request.GET.get("q", "").strip()[:100],
		),
	)


@login_required
def conversation_history(request):
	search = request.GET.get("q", "").strip()[:100]
	conversations = ChatConversation.objects.filter(user=request.user)
	if search:
		conversations = conversations.filter(title__icontains=search)
	page = Paginator(conversations.order_by("-updated_at", "-pk"), 20).get_page(
		request.GET.get("page"),
	)
	return render(
		request,
		"ai_assistant/conversation_history.html",
		{
			"page_obj": page,
			"search": search,
			"dashboard_route": _dashboard_route(request.user),
		},
	)


@login_required
def ai_status(request):
	if not has_admin_access(request.user):
		raise PermissionDenied
	last_result = cache.get("ai_assistant:last_diagnostic")
	configuration = None
	configuration_error = ""
	try:
		configuration = AIConfiguration.from_environment()
	except AIServiceError as error:
		configuration_error = str(error)

	if request.method == "POST":
		if configuration_error:
			result = {
				"status": "FAIL",
				"message": configuration_error,
				"provider": settings.AI_PROVIDER,
				"model": "",
			}
		else:
			service = AIService(configuration=configuration)
			try:
				model_info = service.check_connection()
				service.generate_text(
					"Reply with a short confirmation that the AI connection works.",
					system_instruction="This is a brief administrator connectivity test.",
					max_output_tokens=64,
				)
			except AIServiceError as error:
				result = {
					"status": "FAIL",
					"message": str(error),
					"provider": configuration.provider,
					"model": configuration.model,
				}
			else:
				result = {
					"status": "PASS",
					"message": "Provider connection and generation test passed.",
					"provider": configuration.provider,
					"model": model_info.get("display_name", configuration.model),
				}
		result["checked_at"] = timezone.now()
		cache.set("ai_assistant:last_diagnostic", result, timeout=30 * 24 * 60 * 60)
		if result["status"] == "PASS":
			messages.success(request, result["message"])
		else:
			messages.error(request, result["message"])
		return redirect("ai_status")

	return render(
		request,
		"ai_assistant/status.html",
		{
			"selected_provider": configuration.provider if configuration else os.getenv("AI_PROVIDER", "gemini"),
			"configured_model": configuration.model if configuration else "",
			"configuration_ok": configuration is not None,
			"configuration_error": configuration_error,
			"connection_status": "Not checked",
			"last_result": last_result,
		},
	)


@login_required
@require_POST
def send_message(request, conversation_id):
	conversation = _conversation_for_user(request.user, conversation_id)
	return _send_question(request, conversation=conversation)


def _send_question(request, conversation=None):
	question = request.POST.get("question", "").strip()
	max_length = settings.AI_CHAT_MAX_QUESTION_LENGTH
	if not question:
		messages.error(request, "Enter a question before sending.")
		return _return_to_chat(request, conversation, request.POST.get("course_id", ""))
	if len(question) > max_length:
		messages.error(request, f"Questions must be {max_length} characters or fewer.")
		return _return_to_chat(request, conversation, request.POST.get("course_id", ""))

	try:
		idempotency_key = uuid.UUID(request.POST.get("idempotency_key", ""))
	except (ValueError, AttributeError):
		messages.error(request, "This chat request could not be validated. Refresh and try again.")
		return _return_to_chat(request, conversation, request.POST.get("course_id", ""))

	if conversation is None:
		course_id = request.POST.get("course_id", "")
		course = permitted_courses(request.user).filter(pk=course_id).first()
		if not course:
			messages.error(request, "Select a course you are authorized to use for AI Chat.")
			return _return_to_chat(request)
		material_id = request.POST.get("material_id", "").strip()
		material = None
		if material_id:
			material = authorized_pdf_materials(request.user, course.pk).filter(
				pk=material_id,
			).first()
			if not material:
				messages.error(request, "Select a published PDF from the selected course.")
				return _return_to_chat(request, selected_course=course.pk)
	else:
		course = conversation.course
		material = conversation.study_material
		if not course or not permitted_courses(request.user).filter(pk=course.pk).exists():
			raise PermissionDenied
		if conversation.material_scope_selected and not material:
			raise PermissionDenied
		if material and not authorized_pdf_materials(request.user, course.pk).filter(
			pk=material.pk,
		).exists():
			raise PermissionDenied

	existing_message = ChatMessage.objects.filter(idempotency_key=idempotency_key).first()
	if existing_message:
		if (
			existing_message.conversation.user_id != request.user.pk
			or existing_message.conversation_id != getattr(conversation, "pk", None)
			and conversation is not None
		):
			raise PermissionDenied
		return redirect("ai_assistant:conversation", conversation_id=existing_message.conversation_id)

	window_start = timezone.now() - timedelta(hours=1)
	request_count = ChatMessage.objects.filter(
		conversation__user=request.user,
		role=ChatMessage.Role.USER,
		created_at__gte=window_start,
	).count()
	if request_count >= settings.AI_CHAT_REQUESTS_PER_HOUR:
		messages.error(request, "You have reached the hourly AI Chat limit. Please try again later.")
		return _return_to_chat(request, conversation)

	try:
		with transaction.atomic():
			if conversation is None:
				conversation = ChatConversation.objects.create(
					user=request.user,
					course=course,
					study_material=material,
					material_scope_selected=bool(material),
					title=_conversation_title(question),
				)
			user_message = ChatMessage.objects.create(
				conversation=conversation,
				role=ChatMessage.Role.USER,
				content=question,
				idempotency_key=idempotency_key,
			)
	except IntegrityError:
		existing_message = ChatMessage.objects.filter(
			idempotency_key=idempotency_key,
		).select_related("conversation").first()
		if existing_message and existing_message.conversation.user_id == request.user.pk:
			return redirect(
				"ai_assistant:conversation",
				conversation_id=existing_message.conversation_id,
			)
		raise

	try:
		answer_chat_question(request.user, conversation, user_message)
	except AIServiceError as error:
		messages.error(request, str(error))
		return redirect("ai_assistant:conversation", conversation_id=conversation.pk)

	conversation.save(update_fields=("updated_at",))
	return redirect("ai_assistant:conversation", conversation_id=conversation.pk)


@login_required
@require_POST
def delete_conversation(request, conversation_id):
	conversation = _conversation_for_user(request.user, conversation_id)
	conversation.delete()
	messages.success(request, "Conversation deleted.")
	return redirect("ai_assistant:history")


@login_required
@require_POST
def clear_conversation(request, conversation_id):
	conversation = _conversation_for_user(request.user, conversation_id)
	conversation.messages.all().delete()
	conversation.title = "New chat"
	conversation.save(update_fields=("title", "updated_at"))
	messages.success(request, "Messages cleared.")
	return redirect("ai_assistant:conversation", conversation_id=conversation.pk)


def _conversation_title(question):
	title = " ".join(question.split())
	title = title.split("?")[0].split(".")[0].strip()
	if len(title) > 76:
		title = title[:73].rsplit(" ", 1)[0] + "..."
	return title or "New chat"


def _dashboard_route(user):
	if has_admin_access(user):
		return "admin_dashboard"
	if user.role == User.Role.TEACHER:
		return "teacher_dashboard"
	if user.role == User.Role.ADMIN:
		return "admin_dashboard"
	return "student_dashboard"


def _student_note_materials(user):
	return StudyMaterial.objects.filter(
		course__in=permitted_courses(user),
		status=StudyMaterial.Status.PUBLISHED,
		material_type=StudyMaterial.MaterialType.PDF,
		pdf_file__gt="",
		course__status=Course.Status.PUBLISHED,
	).select_related("course", "subject").order_by("course__title", "title", "pk")


@role_required(User.Role.STUDENT)
def notes_home(request):
	return render(request, "ai_assistant/notes.html", {
		"courses": permitted_courses(request.user).select_related("subject").order_by("title"),
		"materials": _student_note_materials(request.user),
		"recent_notes": AIGeneratedNote.objects.filter(
			user=request.user,
		).select_related("study_material")[:8],
		"note_types": AIGeneratedNote.NoteType.choices,
	})


@role_required(User.Role.STUDENT)
@require_POST
def generate_note(request):
	material_id = request.POST.get("material_id", "").strip()
	if not material_id.isdecimal():
		messages.error(request, "Select a published PDF from a course you are enrolled in.")
		return redirect("ai_notes:notes")
	material = _student_note_materials(request.user).filter(pk=material_id).first()
	if material is None:
		messages.error(request, "Select a published PDF from a course you are enrolled in.")
		return redirect("ai_notes:notes")
	try:
		note = generate_notes(
			material=material,
			note_type=request.POST.get("note_type", ""),
			user=request.user,
		)
	except AIServiceError as error:
		messages.error(request, str(error))
		return redirect("ai_notes:notes")
	except PermissionDenied:
		messages.error(request, "You are no longer authorized to use that study material.")
		return redirect("ai_notes:notes")
	return redirect("ai_notes:notes_detail", pk=note.pk)


@role_required(User.Role.STUDENT)
def notes_history(request):
	page = Paginator(
		AIGeneratedNote.objects.filter(user=request.user).select_related("study_material"),
		20,
	).get_page(request.GET.get("page"))
	return render(request, "ai_assistant/notes_history.html", {"page_obj": page})


@role_required(User.Role.STUDENT)
def note_detail(request, pk):
	note = get_object_or_404(
		AIGeneratedNote.objects.select_related("study_material", "study_material__course"),
		pk=pk,
		user=request.user,
	)
	return render(request, "ai_assistant/note_detail.html", {"note": note})


@role_required(User.Role.STUDENT)
@require_POST
def delete_note(request, pk):
	note = get_object_or_404(AIGeneratedNote, pk=pk, user=request.user)
	note.delete()
	messages.success(request, "Generated notes deleted.")
	return redirect("ai_notes:notes_history")


@role_required(User.Role.STUDENT)
def question_paper_home(request):
	return redirect("question_papers:upload")


@role_required(User.Role.STUDENT)
def question_paper_upload(request):
	courses = permitted_courses(request.user).select_related("subject").order_by("title")
	if request.method == "POST":
		course = courses.filter(pk=request.POST.get("course_id", "")).first()
		title = request.POST.get("title", "").strip()[:200]
		uploaded = request.FILES.get("pdf_file")
		if not course or not title or not uploaded:
			messages.error(request, "Select an enrolled course, enter a title, and choose a PDF.")
			return redirect("question_papers:upload")
		max_size = int(getattr(settings, "QUESTION_PAPER_MAX_SIZE", 20 * 1024 * 1024))
		if not uploaded.name.lower().endswith(".pdf"):
			messages.error(request, "Upload a PDF file.")
			return redirect("question_papers:upload")
		if request.POST.get("subject_id") != str(course.subject_id):
			messages.error(request, "Select the subject assigned to the chosen course.")
			return redirect("question_papers:upload")
		if uploaded.size <= 0 or uploaded.size > max_size:
			limit_mb = max(1, (max_size + 1024 * 1024 - 1) // (1024 * 1024))
			messages.error(request, f"Question paper PDFs must be non-empty and {limit_mb} MB or smaller.")
			return redirect("question_papers:upload")
		try:
			content = uploaded.read(max_size + 1)
			questions = extract_questions_from_pdf(content)
		except AIServiceError as error:
			messages.error(request, str(error))
			return redirect("question_papers:upload")
		finally:
			uploaded.seek(0)
		if len(content) > max_size:
			messages.error(request, "Question paper PDFs must be 20 MB or smaller.")
			return redirect("question_papers:upload")
		with transaction.atomic():
			paper = QuestionPaper.objects.create(
				student=request.user,
				course=course,
				subject=course.subject,
				title=title,
				pdf_file=uploaded,
				extraction_status=(
					QuestionPaper.ExtractionStatus.EXTRACTED if questions
					else QuestionPaper.ExtractionStatus.NEEDS_REVIEW
				),
			)
			ExtractedQuestion.objects.bulk_create([
				ExtractedQuestion(question_paper=paper, **question)
				for question in questions
			])
		if questions:
			messages.success(request, f"Uploaded paper and extracted {len(questions)} questions. Review them before generating answers.")
		else:
			messages.info(request, "The PDF text was readable, but no numbered questions were identified. Add questions manually.")
		return redirect("question_papers:questions", pk=paper.pk)
	max_size = int(getattr(settings, "QUESTION_PAPER_MAX_SIZE", 20 * 1024 * 1024))
	return render(request, "ai_assistant/question_paper_upload.html", {
		"courses": courses,
		"max_upload_mb": max(1, (max_size + 1024 * 1024 - 1) // (1024 * 1024)),
	})


def _owned_question_paper(user, pk):
	return get_object_or_404(
		QuestionPaper.objects.select_related("course", "subject"),
		pk=pk,
		student=user,
	)


@role_required(User.Role.STUDENT)
def question_paper_questions(request, pk):
	paper = _owned_question_paper(request.user, pk)
	if request.method == "POST":
		action = request.POST.get("action", "")
		question_id = request.POST.get("question_id", "")
		if action == "delete":
			question = get_object_or_404(paper.questions, pk=question_id)
			question.delete()
			messages.success(request, "Question removed.")
		elif action in {"edit", "add"}:
			text = request.POST.get("question_text", "").strip()[:8000]
			number = request.POST.get("question_number", "").strip()[:30]
			marks_value = request.POST.get("marks", "").strip()
			if not text or not number or (
				marks_value and (not marks_value.isdecimal() or int(marks_value) > 999)
			):
				messages.error(request, "Enter a question number and question text. Marks must be a whole number.")
				return redirect("question_papers:questions", pk=paper.pk)
			marks = int(marks_value) if marks_value else None
			if action == "edit":
				question = get_object_or_404(paper.questions, pk=question_id)
				changed = (
					question.question_number != number
					or question.question_text != text
					or question.marks != marks
				)
				question.question_number = number
				question.question_text = text
				question.marks = marks
				question.save(update_fields=("question_number", "question_text", "marks"))
				if changed:
					question.generated_answers.all().delete()
				messages.success(request, "Question updated.")
			else:
				order = (paper.questions.aggregate(max_order=models.Max("order"))["max_order"] or 0) + 1
				ExtractedQuestion.objects.create(
					question_paper=paper,
					question_number=number,
					question_text=text,
					marks=marks,
					page_number=1,
					order=order,
				)
				messages.success(request, "Question added.")
		else:
			messages.error(request, "Choose a valid question action.")
		return redirect("question_papers:questions", pk=paper.pk)
	return render(request, "ai_assistant/question_review.html", {
		"paper": paper,
		"questions": paper.questions.all(),
		"answer_types": GeneratedAnswer.AnswerType.choices,
	})


@role_required(User.Role.STUDENT)
@require_POST
def generate_question_paper_answers(request, pk):
	paper = _owned_question_paper(request.user, pk)
	answer_type = request.POST.get("answer_type", "")
	if answer_type not in GeneratedAnswer.AnswerType.values:
		messages.error(request, "Select a valid answer length.")
		return redirect("question_papers:questions", pk=paper.pk)
	questions = list(paper.questions.all())
	if not questions:
		messages.error(request, "Add at least one question before generating answers.")
		return redirect("question_papers:questions", pk=paper.pk)
	created = 0
	for question in questions:
		if question.generated_answers.filter(student=request.user, answer_type=answer_type).exists():
			continue
		try:
			generate_question_answer(question, answer_type, None, request.user)
		except AIServiceError as error:
			messages.error(request, f"Question {question.question_number}: {error}")
			continue
		created += 1
	if created:
		messages.success(request, f"Generated {created} answer(s). Existing answers of this length were kept.")
	elif not any(
		question.generated_answers.filter(student=request.user, answer_type=answer_type).exists()
		for question in questions
	):
		messages.error(request, "No answers were generated. Check that relevant published course PDFs are available.")
	else:
		messages.info(request, "Answers of this length already exist. Use Regenerate Answer to replace one.")
	return redirect("question_papers:answers", pk=paper.pk)


@role_required(User.Role.STUDENT)
def question_paper_answers(request, pk):
	paper = _owned_question_paper(request.user, pk)
	if request.method == "POST":
		question = get_object_or_404(paper.questions, pk=request.POST.get("question_id", ""))
		answer_type = request.POST.get("answer_type", "")
		try:
			generate_question_answer(question, answer_type, None, request.user)
		except AIServiceError as error:
			messages.error(request, str(error))
		else:
			messages.success(request, f"Regenerated answer for question {question.question_number}.")
		return redirect("question_papers:answers", pk=paper.pk)
	answers = GeneratedAnswer.objects.filter(
		question__question_paper=paper,
		student=request.user,
	).select_related("question").order_by("question__order", "-created_at", "-pk")
	return render(request, "ai_assistant/question_answers.html", {
		"paper": paper,
		"answers": answers,
		"answer_types": GeneratedAnswer.AnswerType.choices,
	})


@role_required(User.Role.STUDENT)
def question_paper_history(request):
	papers = QuestionPaper.objects.filter(student=request.user).select_related(
		"course", "subject",
	).prefetch_related("questions")
	recent_answers = GeneratedAnswer.objects.filter(student=request.user).select_related(
		"question", "question__question_paper",
	).order_by("-created_at", "-pk")[:8]
	return render(request, "ai_assistant/question_paper_history.html", {
		"papers": papers,
		"recent_answers": recent_answers,
	})


@role_required(User.Role.STUDENT)
@require_POST
def delete_question_paper(request, pk):
	paper = _owned_question_paper(request.user, pk)
	paper.delete()
	messages.success(request, "Question paper and its answers were deleted.")
	return redirect("question_papers:history")


def _quiz_materials(user):
	return StudyMaterial.objects.filter(
		course__in=permitted_courses(user),
		status=StudyMaterial.Status.PUBLISHED,
		material_type=StudyMaterial.MaterialType.PDF,
		pdf_file__gt="",
		course__status=Course.Status.PUBLISHED,
	).select_related("course", "subject").order_by("course__title", "title", "pk")


@role_required(User.Role.STUDENT)
def quiz_home(request):
	return render(request, "ai_assistant/quiz_generator.html", {
		"courses": permitted_courses(request.user).select_related("subject").order_by("title"),
		"materials": _quiz_materials(request.user),
		"difficulties": AIQuiz.Difficulty.choices,
		"question_counts": QUESTION_COUNTS,
	})


@role_required(User.Role.STUDENT)
@require_POST
def generate_ai_quiz(request):
	material_id = request.POST.get("material_id", "").strip()
	if not material_id.isdecimal():
		messages.error(request, "Select a published PDF from a course you are enrolled in.")
		return redirect("ai_quiz:generator")
	material = _quiz_materials(request.user).filter(pk=material_id).first()
	if material is None:
		messages.error(request, "Select a published PDF from a course you are enrolled in.")
		return redirect("ai_quiz:generator")
	try:
		quiz = generate_quiz(
			material,
			request.POST.get("difficulty", ""),
			request.POST.get("number_of_questions", ""),
			request.user,
		)
	except AIServiceError as error:
		messages.error(request, str(error))
		return redirect("ai_quiz:generator")
	except PermissionDenied:
		messages.error(request, "You are not authorized to use that study material.")
		return redirect("ai_quiz:generator")
	return redirect("ai_quiz:attempt", pk=quiz.pk)


@role_required(User.Role.STUDENT)
def quiz_attempt(request, pk):
	quiz = get_object_or_404(
		AIQuiz.objects.select_related("course", "study_material").prefetch_related("questions"),
		pk=pk,
		student=request.user,
	)
	return render(request, "ai_assistant/quiz_attempt.html", {
		"quiz": quiz,
		"questions": quiz.questions.all(),
		"submission_key": uuid.uuid4(),
	})


@role_required(User.Role.STUDENT)
@require_POST
def submit_ai_quiz(request, pk):
	quiz = get_object_or_404(AIQuiz, pk=pk, student=request.user)
	try:
		submission_key = valid_submission_key(request.POST.get("submission_key"))
	except AIServiceError as error:
		messages.error(request, str(error))
		return redirect("ai_quiz:attempt", pk=quiz.pk)

	existing = AIQuizAttempt.objects.filter(
		submission_key=submission_key,
		quiz=quiz,
		student=request.user,
	).first()
	if existing:
		return redirect("ai_quiz:result", attempt_id=existing.pk)

	questions = list(quiz.questions.order_by("order", "pk"))
	correct_count = incorrect_count = 0
	answers = []
	for question in questions:
		selected = request.POST.get(f"answer_{question.pk}", "")
		if selected not in ("", *AIQuizQuestion.Option.values):
			messages.error(request, "One or more submitted answers were invalid.")
			return redirect("ai_quiz:attempt", pk=quiz.pk)
		is_correct = bool(selected) and selected == question.correct_answer
		correct_count += int(is_correct)
		incorrect_count += int(bool(selected) and not is_correct)
		answers.append((question, selected, is_correct))

	try:
		with transaction.atomic():
			AIQuiz.objects.select_for_update().get(pk=quiz.pk, student=request.user)
			attempt = AIQuizAttempt.objects.create(
				quiz=quiz,
				student=request.user,
				score=correct_count,
				percentage=round(correct_count * 100 / quiz.total_questions, 2),
				total_questions=quiz.total_questions,
				correct_answers=correct_count,
				incorrect_answers=incorrect_count,
				submission_key=submission_key,
			)
			AIQuizAnswer.objects.bulk_create([
				AIQuizAnswer(
					attempt=attempt,
					question=question,
					selected_answer=selected,
					is_correct=is_correct,
				)
				for question, selected, is_correct in answers
			])
	except IntegrityError:
		existing = AIQuizAttempt.objects.filter(
			submission_key=submission_key,
			quiz=quiz,
			student=request.user,
		).first()
		if existing:
			return redirect("ai_quiz:result", attempt_id=existing.pk)
		raise
	return redirect("ai_quiz:result", attempt_id=attempt.pk)


@role_required(User.Role.STUDENT)
def quiz_result(request, attempt_id):
	attempt = get_object_or_404(
		AIQuizAttempt.objects.select_related("quiz", "quiz__course", "quiz__study_material")
		.prefetch_related("answers__question"),
		pk=attempt_id,
		student=request.user,
	)
	answers = []
	for answer in attempt.answers.select_related("question").order_by("question__order"):
		options = answer.question.options
		answers.append({
			"answer": answer,
			"selected_text": options.get(answer.selected_answer, ""),
			"correct_text": options[answer.question.correct_answer],
		})
	return render(request, "ai_assistant/quiz_result.html", {
		"attempt": attempt,
		"answers": answers,
		"unanswered": attempt.unanswered_answers,
		"chart_data": {
			"correct": attempt.correct_answers,
			"incorrect": attempt.incorrect_answers,
			"unanswered": attempt.unanswered_answers,
		},
	})


@role_required(User.Role.STUDENT)
def quiz_history(request):
	attempts = AIQuizAttempt.objects.filter(student=request.user).select_related(
		"quiz", "quiz__course", "quiz__study_material",
	)
	page = Paginator(attempts, 20).get_page(request.GET.get("page"))
	return render(request, "ai_assistant/quiz_history.html", {"page_obj": page})


def _return_to_chat(request, conversation=None, selected_course=None):
	if conversation:
		return redirect("ai_assistant:conversation", conversation_id=conversation.pk)
	if selected_course:
		url = reverse("ai_assistant:new")
		return redirect(f"{url}?{urlencode({'course_id': selected_course})}")
	return redirect("ai_assistant:new")
