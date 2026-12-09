from django.conf import settings
from django.core.files.storage import storages
from django.db import models, transaction
from uuid import uuid4

from courses.models import Course
from materials.models import StudyMaterial


question_paper_storage = storages.create_storage({
	"BACKEND": "ai_assistant.storage.PrivateQuestionPaperStorage",
	"OPTIONS": {},
})


def question_paper_path(instance, filename):
	return f"question_papers/{uuid4().hex}.pdf"


class ChatConversation(models.Model):
	user = models.ForeignKey(
		settings.AUTH_USER_MODEL,
		on_delete=models.CASCADE,
		related_name="ai_conversations",
	)
	title = models.CharField(max_length=200, default="New chat")
	course = models.ForeignKey(
		Course,
		on_delete=models.SET_NULL,
		null=True,
		blank=True,
		related_name="ai_conversations",
	)
	study_material = models.ForeignKey(
		StudyMaterial,
		on_delete=models.SET_NULL,
		null=True,
		blank=True,
		related_name="ai_conversations",
	)
	material_scope_selected = models.BooleanField(default=False)
	created_at = models.DateTimeField(auto_now_add=True)
	updated_at = models.DateTimeField(auto_now=True)

	class Meta:
		ordering = ("-updated_at", "-pk")
		indexes = [
			models.Index(fields=("user", "-updated_at"), name="ai_chat_user_updated_idx"),
			models.Index(fields=("user", "title"), name="ai_chat_user_title_idx"),
		]

	def __str__(self):
		return self.title


class ChatMessage(models.Model):
	class Role(models.TextChoices):
		USER = "user", "User"
		ASSISTANT = "assistant", "Assistant"

	conversation = models.ForeignKey(
		ChatConversation,
		on_delete=models.CASCADE,
		related_name="messages",
	)
	role = models.CharField(max_length=10, choices=Role.choices)
	content = models.TextField()
	provider = models.CharField(max_length=20, blank=True)
	model_name = models.CharField(max_length=200, blank=True)
	idempotency_key = models.UUIDField(null=True, blank=True, unique=True)
	created_at = models.DateTimeField(auto_now_add=True)

	class Meta:
		ordering = ("created_at", "pk")
		indexes = [
			models.Index(fields=("conversation", "created_at"), name="ai_msg_conv_created_idx"),
			models.Index(fields=("conversation", "role"), name="ai_msg_conv_role_idx"),
		]

	def __str__(self):
		return f"{self.get_role_display()} message in {self.conversation_id}"


class ChatSource(models.Model):
	message = models.ForeignKey(
		ChatMessage,
		on_delete=models.CASCADE,
		related_name="sources",
	)
	study_material = models.ForeignKey(
		StudyMaterial,
		on_delete=models.CASCADE,
		related_name="ai_chat_sources",
	)
	page_number = models.PositiveIntegerField()
	chunk_index = models.PositiveIntegerField(default=0)
	excerpt = models.TextField()
	excerpt_hash = models.CharField(max_length=64)
	created_at = models.DateTimeField(auto_now_add=True)

	class Meta:
		ordering = ("study_material__title", "page_number", "pk")
		constraints = [
			models.UniqueConstraint(
				fields=("message", "study_material", "page_number", "excerpt_hash"),
				name="unique_ai_chat_source_excerpt",
			),
		]
		indexes = [
			models.Index(fields=("study_material", "page_number"), name="ai_source_material_page_idx"),
		]

	def __str__(self):
		return f"{self.study_material.title}, page {self.page_number}"


class DocumentChunk(models.Model):
	study_material = models.ForeignKey(
		StudyMaterial,
		on_delete=models.CASCADE,
		related_name="ai_document_chunks",
	)
	page_number = models.PositiveIntegerField()
	chunk_index = models.PositiveIntegerField()
	text = models.TextField()
	content_hash = models.CharField(max_length=64)
	source_fingerprint = models.CharField(max_length=64)
	created_at = models.DateTimeField(auto_now_add=True)
	updated_at = models.DateTimeField(auto_now=True)

	class Meta:
		ordering = ("study_material_id", "page_number", "chunk_index")
		constraints = [
			models.UniqueConstraint(
				fields=("study_material", "page_number", "chunk_index"),
				name="unique_ai_document_chunk",
			),
		]
		indexes = [
			models.Index(fields=("study_material", "page_number"), name="ai_chunk_material_page_idx"),
			models.Index(fields=("content_hash",), name="ai_chunk_content_hash_idx"),
		]

	def __str__(self):
		return f"{self.study_material.title}, page {self.page_number}"


class AIGeneratedNote(models.Model):
	class NoteType(models.TextChoices):
		SIMPLIFIED = "simplified", "Simplified Notes"
		CHAPTER_SUMMARY = "chapter_summary", "Chapter-wise Summary"
		KEY_POINTS = "key_points", "Important Key Points"
		EXAM_NOTES = "exam_notes", "Exam Preparation Notes"

	user = models.ForeignKey(
		settings.AUTH_USER_MODEL,
		on_delete=models.CASCADE,
		related_name="ai_generated_notes",
	)
	study_material = models.ForeignKey(
		StudyMaterial,
		on_delete=models.CASCADE,
		related_name="ai_generated_notes",
	)
	note_type = models.CharField(max_length=20, choices=NoteType.choices)
	title = models.CharField(max_length=200)
	generated_content = models.TextField()
	provider = models.CharField(max_length=20)
	created_at = models.DateTimeField(auto_now_add=True)

	class Meta:
		ordering = ("-created_at", "-pk")
		indexes = [
			models.Index(fields=("user", "-created_at"), name="ai_note_user_created_idx"),
		]

	def __str__(self):
		return f"{self.title} ({self.get_note_type_display()})"


class AIQuiz(models.Model):
	class Difficulty(models.TextChoices):
		EASY = "easy", "Easy"
		MEDIUM = "medium", "Medium"
		HARD = "hard", "Hard"

	student = models.ForeignKey(
		settings.AUTH_USER_MODEL,
		on_delete=models.CASCADE,
		related_name="ai_quizzes",
	)
	course = models.ForeignKey(
		Course,
		on_delete=models.CASCADE,
		related_name="ai_quizzes",
	)
	study_material = models.ForeignKey(
		StudyMaterial,
		on_delete=models.CASCADE,
		related_name="ai_quizzes",
	)
	title = models.CharField(max_length=200)
	difficulty = models.CharField(max_length=10, choices=Difficulty.choices)
	total_questions = models.PositiveSmallIntegerField()
	created_at = models.DateTimeField(auto_now_add=True)

	class Meta:
		ordering = ("-created_at", "-pk")
		constraints = [
			models.CheckConstraint(
				condition=models.Q(total_questions__gte=1, total_questions__lte=20),
				name="ai_quiz_question_count_1_20",
			),
		]
		indexes = [
			models.Index(fields=("student", "-created_at"), name="ai_quiz_student_created_idx"),
		]

	def __str__(self):
		return self.title


class AIQuizQuestion(models.Model):
	class Option(models.TextChoices):
		A = "A", "A"
		B = "B", "B"
		C = "C", "C"
		D = "D", "D"

	quiz = models.ForeignKey(AIQuiz, on_delete=models.CASCADE, related_name="questions")
	question_text = models.TextField()
	option_a = models.TextField()
	option_b = models.TextField()
	option_c = models.TextField()
	option_d = models.TextField()
	correct_answer = models.CharField(max_length=1, choices=Option.choices)
	explanation = models.TextField()
	order = models.PositiveSmallIntegerField()

	class Meta:
		ordering = ("order", "pk")
		constraints = [
			models.UniqueConstraint(fields=("quiz", "order"), name="unique_ai_quiz_question_order"),
		]

	def __str__(self):
		return f"Question {self.order} for {self.quiz}"

	@property
	def options(self):
		return {
			"A": self.option_a,
			"B": self.option_b,
			"C": self.option_c,
			"D": self.option_d,
		}


class AIQuizAttempt(models.Model):
	quiz = models.ForeignKey(AIQuiz, on_delete=models.CASCADE, related_name="attempts")
	student = models.ForeignKey(
		settings.AUTH_USER_MODEL,
		on_delete=models.CASCADE,
		related_name="ai_quiz_attempts",
	)
	score = models.PositiveSmallIntegerField()
	percentage = models.DecimalField(max_digits=5, decimal_places=2)
	total_questions = models.PositiveSmallIntegerField()
	correct_answers = models.PositiveSmallIntegerField()
	incorrect_answers = models.PositiveSmallIntegerField()
	submission_key = models.UUIDField(unique=True)
	submitted_at = models.DateTimeField(auto_now_add=True)

	class Meta:
		ordering = ("-submitted_at", "-pk")
		constraints = [
			models.CheckConstraint(
				condition=models.Q(percentage__gte=0, percentage__lte=100),
				name="ai_quiz_attempt_percentage_0_100",
			),
		]
		indexes = [
			models.Index(fields=("student", "-submitted_at"), name="ai_quiz_attempt_student_idx"),
		]

	def __str__(self):
		return f"{self.quiz} attempt by {self.student}"

	@property
	def unanswered_answers(self):
		return self.total_questions - self.correct_answers - self.incorrect_answers


class AIQuizAnswer(models.Model):
	attempt = models.ForeignKey(
		AIQuizAttempt,
		on_delete=models.CASCADE,
		related_name="answers",
	)
	question = models.ForeignKey(
		AIQuizQuestion,
		on_delete=models.CASCADE,
		related_name="attempt_answers",
	)
	selected_answer = models.CharField(
		max_length=1,
		choices=[("", "Unanswered"), *AIQuizQuestion.Option.choices],
		blank=True,
	)
	is_correct = models.BooleanField(default=False)

	class Meta:
		constraints = [
			models.UniqueConstraint(
				fields=("attempt", "question"),
				name="unique_ai_quiz_attempt_answer",
			),
		]

	def __str__(self):
		return f"Answer for {self.question} in attempt {self.attempt_id}"


class QuestionPaper(models.Model):
	class ExtractionStatus(models.TextChoices):
		EXTRACTED = "extracted", "Questions extracted"
		NEEDS_REVIEW = "needs_review", "Manual question review needed"

	student = models.ForeignKey(
		settings.AUTH_USER_MODEL,
		on_delete=models.CASCADE,
		related_name="ai_question_papers",
	)
	course = models.ForeignKey(
		Course,
		on_delete=models.PROTECT,
		related_name="ai_question_papers",
	)
	subject = models.ForeignKey(
		"courses.Subject",
		on_delete=models.PROTECT,
		related_name="ai_question_papers",
	)
	title = models.CharField(max_length=200)
	pdf_file = models.FileField(
		upload_to=question_paper_path,
		storage=question_paper_storage,
	)
	extraction_status = models.CharField(
		max_length=20,
		choices=ExtractionStatus.choices,
		default=ExtractionStatus.NEEDS_REVIEW,
	)
	created_at = models.DateTimeField(auto_now_add=True)

	class Meta:
		ordering = ("-created_at", "-pk")
		indexes = [
			models.Index(fields=("student", "-created_at"), name="ai_qpaper_student_created_idx"),
			models.Index(fields=("course", "subject"), name="ai_qpaper_course_subject_idx"),
		]

	def delete(self, *args, **kwargs):
		storage = self.pdf_file.storage
		name = self.pdf_file.name
		result = super().delete(*args, **kwargs)
		if name:
			transaction.on_commit(lambda: storage.delete(name))
		return result

	def __str__(self):
		return self.title


class ExtractedQuestion(models.Model):
	question_paper = models.ForeignKey(
		QuestionPaper,
		on_delete=models.CASCADE,
		related_name="questions",
	)
	question_number = models.CharField(max_length=30)
	question_text = models.TextField()
	marks = models.PositiveSmallIntegerField(null=True, blank=True)
	page_number = models.PositiveIntegerField(default=1)
	order = models.PositiveIntegerField()

	class Meta:
		ordering = ("order", "pk")
		constraints = [
			models.UniqueConstraint(
				fields=("question_paper", "order"),
				name="unique_ai_qpaper_question_order",
			),
		]
		indexes = [
			models.Index(fields=("question_paper", "order"), name="ai_qquestion_paper_order_idx"),
		]

	def __str__(self):
		return f"{self.question_number} in {self.question_paper}"


class GeneratedAnswer(models.Model):
	class AnswerType(models.TextChoices):
		SHORT = "short", "Short Answer"
		MEDIUM = "medium", "Medium Answer"
		DETAILED = "detailed", "Detailed Answer"

	question = models.ForeignKey(
		ExtractedQuestion,
		on_delete=models.CASCADE,
		related_name="generated_answers",
	)
	student = models.ForeignKey(
		settings.AUTH_USER_MODEL,
		on_delete=models.CASCADE,
		related_name="ai_generated_answers",
	)
	answer_type = models.CharField(max_length=10, choices=AnswerType.choices)
	generated_content = models.TextField()
	provider = models.CharField(max_length=20)
	model_name = models.CharField(max_length=200, blank=True)
	source_references = models.JSONField(default=list, blank=True)
	created_at = models.DateTimeField(auto_now_add=True)

	class Meta:
		ordering = ("question__order", "-created_at", "-pk")
		constraints = [
			models.UniqueConstraint(
				fields=("question", "student", "answer_type"),
				name="unique_ai_answer_question_student_type",
			),
		]
		indexes = [
			models.Index(fields=("student", "-created_at"), name="ai_answer_student_created_idx"),
			models.Index(fields=("question", "answer_type"), name="ai_answer_question_type_idx"),
		]

	def __str__(self):
		return f"{self.get_answer_type_display()} for {self.question}"
