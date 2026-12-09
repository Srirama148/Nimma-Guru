from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator
from django.db import models
from django.utils import timezone
from django.utils.text import slugify


def validate_course_thumbnail_size(image):
    if image.size > 5 * 1024 * 1024:
        raise ValidationError("Course thumbnails must be 5 MB or smaller.")


class CourseCategory(models.Model):
    name = models.CharField(max_length=100, unique=True)
    slug = models.SlugField(max_length=120, unique=True, blank=True)
    description = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("name",)
        verbose_name_plural = "course categories"

    def save(self, *args, **kwargs):
        if not self.slug:
            base_slug = slugify(self.name) or "category"
            candidate = base_slug
            index = 2
            while CourseCategory.objects.exclude(pk=self.pk).filter(slug=candidate).exists():
                candidate = f"{base_slug}-{index}"
                index += 1
            self.slug = candidate
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name




class Subject(models.Model):
    DEPARTMENT_CHOICES = [
        ("CSE", "Computer Science Engineering"),
        ("ISE", "Information Science Engineering"),
        ("ECE", "Electronics and Communication Engineering"),
        ("EEE", "Electrical and Electronics Engineering"),
        ("MECH", "Mechanical Engineering"),
        ("CIVIL", "Civil Engineering"),
        ("AIML", "Artificial Intelligence and Machine Learning"),
        ("MBA", "Management Studies"),
        ("MCA", "Master of Computer Applications"),
        ("CHEM", "Chemical Engineering"),
        ("BIO", "Biotechnology"),
        ("M.TECH", "Master of Technology"),
        ("B.PHARM", "Bachelor of Pharmacy"),
        ("D.PHARM", "Diploma in Pharmacy"),
        ("M.PHARM", "Master of Pharmacy"),
    ]

    SEMESTER_CHOICES = [
        (semester, f"Semester {semester}")
        for semester in range(1, 9)
    ]

    name = models.CharField(max_length=150)
    subject_code = models.CharField(max_length=30, unique=True)
    department = models.CharField(
        max_length=120,
        choices=DEPARTMENT_CHOICES,
    )
    semester = models.PositiveSmallIntegerField(
        choices=SEMESTER_CHOICES,
    )
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.name} ({self.subject_code})"



class Meta:
        ordering = ("department", "semester", "name")
        constraints = [
            models.CheckConstraint(
                condition=models.Q(semester__gte=1, semester__lte=8),
                name="subject_semester_between_1_and_8",
            ),
            models.UniqueConstraint(
                fields=("name", "department", "semester"),
                name="unique_subject_department_semester",
            ),
        ]

def __str__(self):
        return f"{self.name} ({self.department}, Semester {self.semester})"


class Course(models.Model):
    class DifficultyLevel(models.TextChoices):
        BEGINNER = "beginner", "Beginner"
        INTERMEDIATE = "intermediate", "Intermediate"
        ADVANCED = "advanced", "Advanced"

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        PUBLISHED = "published", "Published"
        ARCHIVED = "archived", "Archived"

    title = models.CharField(max_length=200)
    slug = models.SlugField(max_length=220, unique=True, blank=True)
    description = models.TextField()
    category = models.ForeignKey(CourseCategory, on_delete=models.PROTECT, related_name="courses")
    subject = models.ForeignKey(Subject, on_delete=models.PROTECT, related_name="courses")
    teacher = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_courses",
    )
    thumbnail = models.ImageField(
        upload_to="course_thumbnails/%Y/%m/",
        blank=True,
        validators=[
            FileExtensionValidator(allowed_extensions=("jpg", "jpeg", "png", "webp")),
            validate_course_thumbnail_size,
        ],
    )
    difficulty_level = models.CharField(max_length=12, choices=DifficultyLevel.choices)
    duration = models.CharField(max_length=80, help_text="For example, 8 weeks or 24 hours.")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-created_at", "-pk")
        indexes = [
            models.Index(fields=("status", "-created_at"), name="course_status_created_idx"),
            models.Index(fields=("teacher", "status"), name="course_teacher_status_idx"),
        ]

    def save(self, *args, **kwargs):
        if not self.slug:
            base_slug = slugify(self.title) or "course"
            candidate = base_slug
            index = 2
            while Course.objects.exclude(pk=self.pk).filter(slug=candidate).exists():
                candidate = f"{base_slug}-{index}"
                index += 1
            self.slug = candidate
        super().save(*args, **kwargs)

    @property
    def department(self):
        return self.subject.department

    @property
    def semester(self):
        return self.subject.semester

    def __str__(self):
        return self.title


class Enrollment(models.Model):
    class Status(models.TextChoices):
        ACTIVE = "active", "In progress"
        COMPLETED = "completed", "Completed"
        CANCELLED = "cancelled", "Cancelled"

    student = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="enrollments",
    )
    course = models.ForeignKey(
        Course,
        on_delete=models.PROTECT,
        related_name="enrollments",
    )
    enrolled_at = models.DateTimeField(auto_now_add=True)
    status = models.CharField(
        max_length=10,
        choices=Status.choices,
        default=Status.ACTIVE,
    )
    completed_at = models.DateTimeField(blank=True, null=True)

    class Meta:
        ordering = ("-enrolled_at", "-pk")
        constraints = [
            models.UniqueConstraint(
                fields=("student", "course"),
                name="unique_student_course_enrollment",
            ),
        ]
        indexes = [
            models.Index(fields=("student", "status"), name="enroll_student_status_idx"),
            models.Index(fields=("course", "status"), name="enroll_course_status_idx"),
        ]

    def clean(self):
        errors = {}
        if self.student_id and self.student.role != self.student.Role.STUDENT:
            errors["student"] = "Only student accounts may enroll in courses."

        course_changed = self._state.adding
        if self.pk:
            old_course_id = type(self).objects.filter(pk=self.pk).values_list("course_id", flat=True).first()
            course_changed = old_course_id != self.course_id
        if course_changed and self.course_id and self.course.status != Course.Status.PUBLISHED:
            errors["course"] = "Only published courses accept enrollments."

        if self.status != self.Status.CANCELLED and self.course_id:
            from materials.models import StudyMaterial

            available_lessons = StudyMaterial.objects.filter(
                course_id=self.course_id,
                status=StudyMaterial.Status.PUBLISHED,
            ).count()
            completed_lessons = LessonProgress.objects.filter(
                enrollment_id=self.pk,
                is_completed=True,
                lesson__status=StudyMaterial.Status.PUBLISHED,
            ).count() if self.pk else 0
            if available_lessons and completed_lessons >= available_lessons:
                self.status = self.Status.COMPLETED
            elif self.status == self.Status.COMPLETED:
                errors["status"] = "Complete all published lessons before completing this enrollment."

        if self.status == self.Status.COMPLETED and not self.completed_at:
            self.completed_at = timezone.now()
        elif self.status != self.Status.COMPLETED:
            self.completed_at = None

        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    @property
    def total_lessons(self):
        if hasattr(self, "available_lessons_count"):
            return self.available_lessons_count
        from materials.models import StudyMaterial

        return StudyMaterial.objects.filter(
            course_id=self.course_id,
            status=StudyMaterial.Status.PUBLISHED,
        ).count()

    @property
    def completed_lessons(self):
        if hasattr(self, "completed_lessons_count"):
            return self.completed_lessons_count
        return self.lesson_progress.filter(
            is_completed=True,
            lesson__status="published",
        ).count()

    @property
    def progress_percentage(self):
        total = self.total_lessons
        if not total:
            return 0
        return min(100, round(self.completed_lessons * 100 / total))

    def refresh_completion_status(self):
        if self.status == self.Status.CANCELLED:
            return self.status

        total = self.total_lessons
        completed = self.completed_lessons
        next_status = (
            self.Status.COMPLETED
            if total > 0 and completed >= total
            else self.Status.ACTIVE
        )
        if self.status != next_status:
            self.status = next_status
            self.completed_at = timezone.now() if next_status == self.Status.COMPLETED else None
            self.save(update_fields=("status", "completed_at"))
        return self.status

    @classmethod
    def sync_course_statuses(cls, course_id):
        for enrollment in cls.objects.filter(course_id=course_id).exclude(status=cls.Status.CANCELLED):
            enrollment.refresh_completion_status()

    def __str__(self):
        return f"{self.student} enrolled in {self.course}"


class LessonProgress(models.Model):
    enrollment = models.ForeignKey(
        Enrollment,
        on_delete=models.CASCADE,
        related_name="lesson_progress",
    )
    lesson = models.ForeignKey(
        "materials.StudyMaterial",
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="lesson_progress",
    )
    is_completed = models.BooleanField(default=False)
    completed_at = models.DateTimeField(blank=True, null=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-updated_at", "-pk")
        constraints = [
            models.UniqueConstraint(
                fields=("enrollment", "lesson"),
                name="unique_enrollment_lesson_progress",
            ),
        ]

    def clean(self):
        errors = {}
        if self.enrollment_id and not self.lesson_id:
            errors["lesson"] = "Select a lesson for this progress record."
        if self.enrollment_id and self.lesson_id:
            if self.enrollment.course_id != self.lesson.course_id:
                errors["lesson"] = "Lesson must belong to the enrolled course."
            if self.lesson.status != "published":
                errors["lesson"] = "Only published lessons can be completed."
            if self.enrollment.status == Enrollment.Status.CANCELLED:
                errors["enrollment"] = "Cancelled enrollments cannot record lesson progress."

        if self.is_completed and not self.completed_at:
            self.completed_at = timezone.now()
        elif not self.is_completed:
            self.completed_at = None

        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.lesson} progress for {self.enrollment}"
