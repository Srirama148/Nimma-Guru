from decimal import Decimal

from django.conf import settings
from django.db import models
from django.utils import timezone

from courses.models import Course, Subject


class Examination(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        PUBLISHED = "published", "Published"
        CLOSED = "closed", "Closed"

    class ExamType(models.TextChoices):
        PRACTICE_QUIZ = "practice_quiz", "Practice Quiz"
        CLASS_TEST = "class_test", "Class Test"
        UNIT_TEST = "unit_test", "Unit Test"
        MIDTERM = "midterm", "Midterm Examination"
        FINAL = "final", "Final Examination"
        ASSIGNMENT = "assignment", "Assignment"
        MOCK_TEST = "mock_test", "Mock Test"
        CUSTOM = "custom", "Custom Exam"

    title = models.CharField(max_length=200)
    description = models.TextField(blank=True, default="")
    teacher = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_examinations",
    )
    course = models.ForeignKey(
        Course,
        on_delete=models.PROTECT,
        related_name="examinations",
    )
    subject = models.ForeignKey(
        Subject,
        on_delete=models.PROTECT,
        related_name="examinations",
    )
    semester = models.PositiveSmallIntegerField(
        choices=[(semester, f"Semester {semester}") for semester in range(1, 9)],
        blank=True,
        null=True,
    )
    academic_year = models.CharField(max_length=20, blank=True, default="")
    class_or_batch = models.CharField(max_length=120, blank=True, default="")
    exam_type = models.CharField(
        max_length=30,
        choices=ExamType.choices,
        default=ExamType.CLASS_TEST,
    )
    duration_minutes = models.PositiveIntegerField(default=30)
    total_marks = models.PositiveIntegerField(default=0)
    passing_marks = models.PositiveIntegerField(default=0)
    passing_percentage = models.PositiveIntegerField(default=50)
    start_time = models.DateTimeField(blank=True, null=True)
    end_time = models.DateTimeField(blank=True, null=True)
    instructions = models.TextField(blank=True, default="")
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.DRAFT)
    max_attempts = models.PositiveIntegerField(default=1)
    shuffle_questions = models.BooleanField(default=False)
    randomize_options = models.BooleanField(default=False)
    allow_review = models.BooleanField(default=True)
    show_results_immediately = models.BooleanField(default=False)
    show_correct_answers_after_release = models.BooleanField(default=False)
    allow_late_submission = models.BooleanField(default=False)
    negative_marking = models.BooleanField(default=False)
    negative_marks_per_wrong_answer = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-created_at", "-pk")
        indexes = [
            models.Index(fields=("teacher", "status"), name="exam_teacher_status_idx"),
            models.Index(fields=("course", "status"), name="exam_course_status_idx"),
            models.Index(fields=("status", "start_time", "end_time"), name="exam_availability_idx"),
            models.Index(fields=("teacher", "exam_type"), name="exam_teacher_type_idx"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(passing_percentage__gte=0, passing_percentage__lte=100),
                name="exam_passing_percentage_range",
            ),
            models.CheckConstraint(
                condition=models.Q(max_attempts__gte=1),
                name="exam_max_attempts_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(duration_minutes__gte=1),
                name="exam_duration_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(negative_marks_per_wrong_answer__gte=0),
                name="exam_negative_marks_non_negative",
            ),
        ]

    def __str__(self):
        return self.title

    @property
    def active_question_set(self):
        return self.question_sets.filter(is_active=True).order_by("-created_at", "-pk").first()

    @property
    def selected_questions(self):
        question_set = self.active_question_set
        if question_set is not None:
            return question_set.questions.order_by("order", "pk")
        return self.questions.order_by("order", "pk")

    @property
    def question_count(self):
        return self.selected_questions.count()

    @property
    def is_available_now(self):
        now = timezone.now()
        if self.status != self.Status.PUBLISHED:
            return False
        if self.start_time and now < self.start_time:
            return False
        if self.end_time and now > self.end_time:
            return False
        return True

    @property
    def maximum_marks(self):
        return self.total_marks or sum(question.marks for question in self.questions.all())

    def save(self, *args, **kwargs):
        if self.subject_id is None and self.course_id:
            self.subject_id = self.course.subject_id
        if self.semester is None and self.course_id:
            self.semester = self.course.subject.semester
        super().save(*args, **kwargs)


class ExamQuestionSet(models.Model):
    class SelectionMode(models.TextChoices):
        MANUAL = "manual", "Manual"
        RANDOM = "random", "Random"

    exam = models.ForeignKey(
        Examination,
        on_delete=models.PROTECT,
        related_name="question_sets",
    )
    title = models.CharField(max_length=200, blank=True, default="")
    selection_mode = models.CharField(max_length=20, choices=SelectionMode.choices, default=SelectionMode.MANUAL)
    selected_count = models.PositiveIntegerField(default=0)
    total_marks = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)
    questions = models.ManyToManyField("ExamQuestion", related_name="question_sets")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-created_at", "-pk")

    def __str__(self):
        return f"{self.exam.title} - {self.title or 'Question Set'}"


class ExamQuestion(models.Model):
    class QuestionType(models.TextChoices):
        MCQ = "mcq", "Multiple Choice"
        MULTIPLE_SELECT = "multiple_select", "Multiple Select"
        TRUE_FALSE = "true_false", "True or False"
        FILL_IN_THE_BLANKS = "fill_in_the_blanks", "Fill in the Blanks"
        SHORT_ANSWER = "short_answer", "Short Answer"
        LONG_ANSWER = "long_answer", "Long Answer"
        DESCRIPTIVE = "descriptive", "Descriptive"
        MATCH_THE_FOLLOWING = "match_the_following", "Match the Following"
        NUMERICAL = "numerical", "Numerical"

    class Difficulty(models.TextChoices):
        EASY = "easy", "Easy"
        MEDIUM = "medium", "Medium"
        HARD = "hard", "Hard"

    class AnswerChoice(models.TextChoices):
        A = "A", "A"
        B = "B", "B"
        C = "C", "C"
        D = "D", "D"

    examination = models.ForeignKey(
        Examination,
        on_delete=models.PROTECT,
        related_name="questions",
    )
    question_type = models.CharField(
        max_length=25,
        choices=QuestionType.choices,
        default=QuestionType.MCQ,
    )
    question_text = models.TextField()
    option_a = models.CharField(max_length=500, blank=True, default="")
    option_b = models.CharField(max_length=500, blank=True, default="")
    option_c = models.CharField(max_length=500, blank=True, default="")
    option_d = models.CharField(max_length=500, blank=True, default="")
    correct_answer = models.CharField(max_length=255, blank=True, default="")
    marks = models.PositiveIntegerField(default=1)
    negative_marks = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    explanation = models.TextField(blank=True, default="")
    answer_key = models.TextField(blank=True, default="")
    difficulty = models.CharField(max_length=12, choices=Difficulty.choices, default=Difficulty.MEDIUM)
    attachment = models.FileField(upload_to="exam_question_files/", blank=True, null=True)
    image = models.ImageField(upload_to="exam_questions/", blank=True, null=True)
    options = models.JSONField(blank=True, default=dict)
    order = models.PositiveIntegerField(default=1)

    class Meta:
        ordering = ("order", "pk")
        indexes = [
            models.Index(fields=("examination", "order"), name="exam_question_order_idx"),
            models.Index(fields=("examination", "question_type"), name="exam_question_type_idx"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(marks__gte=1),
                name="exam_question_marks_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(negative_marks__gte=0),
                name="exam_question_negative_marks_non_negative",
            ),
        ]

    @property
    def is_objective(self):
        return self.question_type in {
            self.QuestionType.MCQ,
            self.QuestionType.MULTIPLE_SELECT,
            self.QuestionType.TRUE_FALSE,
            self.QuestionType.FILL_IN_THE_BLANKS,
            self.QuestionType.MATCH_THE_FOLLOWING,
            self.QuestionType.NUMERICAL,
        }

    @property
    def is_manual_review(self):
        return self.question_type in {
            self.QuestionType.SHORT_ANSWER,
            self.QuestionType.LONG_ANSWER,
            self.QuestionType.DESCRIPTIVE,
        }

    def __str__(self):
        return f"{self.examination.title} - Q{self.order}"


class ExamAssignment(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        ACTIVE = "active", "Active"
        CLOSED = "closed", "Closed"
        CANCELLED = "cancelled", "Cancelled"

    exam = models.ForeignKey(Examination, on_delete=models.PROTECT, related_name="assignments")
    course = models.ForeignKey(Course, on_delete=models.PROTECT, related_name="exam_assignments", blank=True, null=True)
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="exam_assignments", blank=True, null=True)
    teacher = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="created_exam_assignments")
    assignment_date = models.DateTimeField(default=timezone.now)
    available_from = models.DateTimeField(blank=True, null=True)
    deadline = models.DateTimeField(blank=True, null=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    max_attempts = models.PositiveIntegerField(default=1)
    allow_late_submission = models.BooleanField(default=False)
    student_instructions = models.TextField(blank=True, default="")
    batch_name = models.CharField(max_length=120, blank=True, default="")

    class Meta:
        ordering = ("-assignment_date", "-pk")
        indexes = [
            models.Index(fields=("exam", "status"), name="exam_assignment_status_idx"),
            models.Index(fields=("student", "status"), name="exam_assign_student_status_idx"),
            models.Index(fields=("course", "status"), name="exam_assign_course_status_idx"),
        ]
        constraints = [
            models.UniqueConstraint(fields=("exam", "student"), name="unique_exam_student_assignment"),
            models.CheckConstraint(condition=models.Q(max_attempts__gte=1), name="exam_assignment_max_attempts_positive"),
        ]

    def __str__(self):
        return f"{self.exam.title} -> {self.student or self.course}"


ExaminationAssignment = ExamAssignment


class ExamAttempt(models.Model):
    class Status(models.TextChoices):
        IN_PROGRESS = "in_progress", "In Progress"
        SUBMITTED = "submitted", "Submitted"
        AUTO_SUBMITTED = "auto_submitted", "Auto Submitted"

    examination = models.ForeignKey(
        Examination,
        on_delete=models.PROTECT,
        related_name="attempts",
    )
    assignment = models.ForeignKey(ExamAssignment, on_delete=models.PROTECT, related_name="attempts", blank=True, null=True)
    student = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="exam_attempts",
    )
    started_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField(blank=True, null=True)
    submitted_at = models.DateTimeField(blank=True, null=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.IN_PROGRESS)
    score = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    percentage = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    passed = models.BooleanField(default=False)
    last_activity_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ("-started_at", "-pk")
        indexes = [
            models.Index(fields=("student", "status"), name="exam_attempt_student_status"),
            models.Index(fields=("examination", "status"), name="exam_attempt_exam_status_idx"),
            models.Index(fields=("assignment", "status"), name="exam_attempt_assign_status_idx"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=("examination", "student", "started_at"),
                name="unique_exam_student_start_time",
            ),
        ]

    def __str__(self):
        return f"{self.student} on {self.examination}"

    @property
    def total_questions(self):
        return self.examination.questions.count()

    @property
    def answered_count(self):
        return self.answers.filter(selected_answer__in=("A", "B", "C", "D")).count()

    @property
    def unanswered_count(self):
        return max(self.total_questions - self.answered_count, 0)

    @property
    def is_expired(self):
        if self.expires_at is None:
            return False
        return timezone.now() >= self.expires_at

    @property
    def current_score(self):
        return Decimal(str(self.score))


ExaminationAttempt = ExamAttempt


class ExamAnswer(models.Model):
    class AnswerChoice(models.TextChoices):
        A = "A", "A"
        B = "B", "B"
        C = "C", "C"
        D = "D", "D"

    attempt = models.ForeignKey(
        ExamAttempt,
        on_delete=models.PROTECT,
        related_name="answers",
    )
    question = models.ForeignKey(
        ExamQuestion,
        on_delete=models.PROTECT,
        related_name="attempt_answers",
    )
    selected_answer = models.CharField(max_length=255, blank=True, default="")
    answer_text = models.TextField(blank=True, default="")
    is_correct = models.BooleanField(default=False)
    awarded_marks = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    is_bookmarked = models.BooleanField(default=False)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [
            models.Index(fields=("attempt", "question"), name="exam_answer_attempt_q_idx"),
            models.Index(fields=("attempt", "is_bookmarked"), name="exam_answer_bookmark_idx"),
        ]
        constraints = [
            models.UniqueConstraint(fields=("attempt", "question"), name="unique_attempt_question_answer"),
        ]

    def __str__(self):
        return f"{self.attempt_id} - Q{self.question_id}"


ExaminationAnswer = ExamAnswer
ExaminationQuestion = ExamQuestion


class ExamOption(models.Model):
    question = models.ForeignKey(ExamQuestion, on_delete=models.PROTECT, related_name="option_items")
    label = models.CharField(max_length=10)
    text = models.TextField()
    is_correct = models.BooleanField(default=False)
    order = models.PositiveSmallIntegerField(default=1)

    class Meta:
        ordering = ("order", "pk")
        constraints = [
            models.UniqueConstraint(fields=("question", "label"), name="unique_question_option_label"),
        ]


class ExamResult(models.Model):
    attempt = models.OneToOneField(ExamAttempt, on_delete=models.PROTECT, related_name="result")
    total_marks = models.PositiveIntegerField(default=0)
    marks_obtained = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    percentage = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    passed = models.BooleanField(default=False)
    evaluation_status = models.CharField(
        max_length=20,
        choices=[("pending", "Pending"), ("evaluated", "Evaluated"), ("published", "Published")],
        default="pending",
    )
    teacher_feedback = models.TextField(blank=True, default="")
    published = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-created_at", "-pk")


class QuestionEvaluation(models.Model):
    answer = models.ForeignKey(ExamAnswer, on_delete=models.PROTECT, related_name="evaluations")
    evaluator = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="evaluated_questions")
    award_marks = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    feedback = models.TextField(blank=True, default="")
    status = models.CharField(max_length=12, choices=[("pending", "Pending"), ("reviewed", "Reviewed")], default="pending")
    evaluated_at = models.DateTimeField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-created_at", "-pk")
