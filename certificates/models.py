from uuid import uuid4

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

from courses.models import Course
from examinations.models import Examination, ExamAttempt
from materials.storage import PrivateMaterialStorage


class Certificate(models.Model):
    class Type(models.TextChoices):
        COURSE_COMPLETION = "course_completion", "Course Completion"
        EXAM_ACHIEVEMENT = "exam_achievement", "Examination Achievement"

    class Status(models.TextChoices):
        ACTIVE = "active", "Valid"
        REVOKED = "revoked", "Revoked"

    certificate_id = models.CharField(max_length=32, unique=True, blank=True)
    certificate_type = models.CharField(max_length=24, choices=Type.choices)
    student = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="certificates",
    )
    course = models.ForeignKey(
        Course,
        on_delete=models.PROTECT,
        related_name="certificates",
        blank=True,
        null=True,
    )
    examination = models.ForeignKey(
        Examination,
        on_delete=models.PROTECT,
        related_name="certificates",
        blank=True,
        null=True,
    )
    attempt = models.ForeignKey(
        ExamAttempt,
        on_delete=models.PROTECT,
        related_name="certificates",
        blank=True,
        null=True,
    )
    student_name = models.CharField(max_length=255)
    achievement_name = models.CharField(max_length=255)
    marks_obtained = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    total_marks = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    percentage = models.DecimalField(max_digits=5, decimal_places=2, blank=True, null=True)
    issue_date = models.DateField(default=timezone.localdate)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ACTIVE)
    pdf = models.FileField(storage=PrivateMaterialStorage(), upload_to="certificates/", blank=True)
    generation_error = models.TextField(blank=True, default="")
    revoked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="revoked_certificates",
        blank=True,
        null=True,
    )
    revoked_at = models.DateTimeField(blank=True, null=True)
    revocation_reason = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-issue_date", "-pk")
        constraints = [
            models.UniqueConstraint(
                fields=("student", "course", "certificate_type"),
                name="cert_student_course_once",
            ),
            models.UniqueConstraint(
                fields=("student", "examination", "certificate_type"),
                name="cert_student_exam_once",
            ),
            models.CheckConstraint(
                condition=(
                    Q(
                        certificate_type="course_completion",
                        course__isnull=False,
                        examination__isnull=True,
                        attempt__isnull=True,
                    )
                    | Q(
                        certificate_type="exam_achievement",
                        course__isnull=False,
                        examination__isnull=False,
                        attempt__isnull=False,
                    )
                ),
                name="cert_type_relationships_valid",
            ),
        ]
        indexes = [
            models.Index(fields=("student", "certificate_type"), name="cert_student_type_idx"),
            models.Index(fields=("status", "issue_date"), name="cert_status_issue_idx"),
        ]

    def save(self, *args, **kwargs):
        if not self.certificate_id:
            self.certificate_id = f"CERT-NG-{self.issue_date.year}-{uuid4().hex[:16].upper()}"
        super().save(*args, **kwargs)

    @property
    def title(self):
        if self.certificate_type == self.Type.COURSE_COMPLETION:
            return "Certificate of Completion"
        return "Certificate of Achievement"

    @property
    def is_valid(self):
        return self.status == self.Status.ACTIVE

    def __str__(self):
        return f"{self.certificate_id} - {self.achievement_name}"
