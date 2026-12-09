
from uuid import uuid4

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files.storage import storages
from django.db import models, transaction
from django.db.models import Q

from courses.models import Course, Subject
from .storage import is_safe_material_name
from .validators import (
    validate_pdf_file,
    validate_video_file,
    validate_video_url,
)


material_storage = storages.create_storage(settings.MATERIALS_STORAGE)


def material_pdf_path(instance, filename):
    return f"materials/pdfs/{uuid4().hex}.pdf"


def material_video_path(instance, filename):
    return f"materials/videos/{uuid4().hex}.mp4"


def _delete_if_unreferenced(storage, name):
    if not name:
        return

    if not (
        is_safe_material_name(name, "pdfs", "pdf")
        or is_safe_material_name(name, "videos", "mp4")
    ):
        return

    if not StudyMaterial.objects.filter(
        Q(pdf_file=name) | Q(video_file=name)
    ).exists():
        storage.delete(name)


class StudyMaterial(models.Model):
    class MaterialType(models.TextChoices):
        PDF = "pdf", "PDF"
        VIDEO = "video", "Video"

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        PUBLISHED = "published", "Published"

    title = models.CharField(max_length=200)
    description = models.TextField()

    course = models.ForeignKey(
        Course,
        on_delete=models.PROTECT,
        related_name="study_materials",
    )
    subject = models.ForeignKey(
        Subject,
        on_delete=models.PROTECT,
        related_name="study_materials",
    )
    semester = models.PositiveSmallIntegerField(
        choices=Subject.SEMESTER_CHOICES
    )
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="uploaded_materials",
    )

    material_type = models.CharField(
        max_length=8,
        choices=MaterialType.choices,
    )

    pdf_file = models.FileField(
        upload_to=material_pdf_path,
        storage=material_storage,
        blank=True,
        validators=[validate_pdf_file],
    )
    video_file = models.FileField(
        upload_to=material_video_path,
        storage=material_storage,
        blank=True,
        validators=[validate_video_file],
    )
    video_url = models.URLField(
        max_length=500,
        blank=True,
        validators=[validate_video_url],
    )
    order = models.PositiveIntegerField(
        default=0,
        blank=True,
        help_text="Position in the course curriculum. Lower numbers appear first.",
    )

    status = models.CharField(
        max_length=10,
        choices=Status.choices,
        default=Status.DRAFT,
    )
    file_size = models.PositiveBigIntegerField(
        default=0,
        editable=False,
    )
    download_count = models.PositiveIntegerField(
        default=0,
        editable=False,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-created_at", "-pk")
        constraints = [
            models.CheckConstraint(
                condition=(
                    # PDF only
                    Q(
                        pdf_file__gt="",
                        video_file="",
                        video_url="",
                    )
                    # Uploaded MP4 only
                    | Q(
                        pdf_file="",
                        video_file__gt="",
                        video_url="",
                    )
                    # YouTube URL only
                    | Q(
                        pdf_file="",
                        video_file="",
                        video_url__gt="",
                    )
                    # PDF plus uploaded MP4
                    | Q(
                        pdf_file__gt="",
                        video_file__gt="",
                        video_url="",
                    )
                    # PDF plus YouTube URL
                    | Q(
                        pdf_file__gt="",
                        video_file="",
                        video_url__gt="",
                    )
                ),
                name="material_file_matches_type",
            ),
            models.CheckConstraint(
                condition=Q(semester__gte=1, semester__lte=8),
                name="material_semester_between_1_and_8",
            ),
        ]
        indexes = [
            models.Index(
                fields=("status", "-created_at"),
                name="material_status_created_idx",
            ),
            models.Index(
                fields=("course", "material_type"),
                name="material_course_type_idx",
            ),
        ]

    def clean(self):
        errors = {}

        # Keep the course teacher ownership rule.
        if self.course_id and self.uploaded_by_id:
            course_teacher_id = (
                Course.objects.filter(pk=self.course_id)
                .values_list("teacher_id", flat=True)
                .first()
            )

            if (
                course_teacher_id
                and course_teacher_id != self.uploaded_by_id
            ):
                errors["uploaded_by"] = (
                    "The uploader must own the selected course."
                )

        # Keep the subject and semester consistency rules.
        if self.course_id and self.subject_id:
            course_subject_id = (
                Course.objects.filter(pk=self.course_id)
                .values_list("subject_id", flat=True)
                .first()
            )

            if (
                course_subject_id
                and course_subject_id != self.subject_id
            ):
                errors["subject"] = (
                    "Select the subject assigned to this course."
                )

            if course_subject_id:
                course_semester = (
                    Subject.objects.filter(pk=course_subject_id)
                    .values_list("semester", flat=True)
                    .first()
                )

                if (
                    course_semester is not None
                    and course_semester != self.semester
                ):
                    errors["semester"] = (
                        "Semester must match the selected course subject."
                    )

        has_pdf = bool(self.pdf_file)
        has_video_file = bool(self.video_file)
        has_video_url = bool(self.video_url)
        has_video = has_video_file or has_video_url

        # At least one resource must be provided.
        if not has_pdf and not has_video:
            errors["pdf_file"] = (
                "Upload a PDF, provide a video URL, "
                "or upload an MP4. At least one resource is required."
            )

        # A video upload and a video URL are alternatives.
        # A PDF may accompany either one.
        if has_video_file and has_video_url:
            errors["video_url"] = (
                "Choose either an uploaded MP4 or a video URL, not both."
            )

        # material_type identifies the primary resource.
        if self.material_type == self.MaterialType.PDF:
            if not has_pdf:
                errors["pdf_file"] = (
                    "PDF type requires a PDF file."
                )

        elif self.material_type == self.MaterialType.VIDEO:
            if not has_video:
                errors["video_file"] = (
                    "Video type requires an uploaded MP4 or video URL."
                )

        else:
            errors["material_type"] = (
                "Choose PDF or video."
            )

        # Validate the YouTube URL when supplied.
        if has_video_url:
            try:
                validate_video_url(self.video_url)
            except ValidationError as error:
                errors["video_url"] = error.messages

        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        self.full_clean()

        old_files = {}
        if self.pk:
            old_files = (
                type(self).objects.filter(pk=self.pk)
                .values("pdf_file", "video_file")
                .first()
                or {}
            )

        # Keep file_size based on the PDF when one is present.
        # Otherwise use the uploaded MP4 size, or zero for URL-only videos.
        self.file_size = (
            self.pdf_file.size
            if self.pdf_file
            else self.video_file.size
            if self.video_file
            else 0
        )

        super().save(*args, **kwargs)

        for field_name in ("pdf_file", "video_file"):
            old_name = old_files.get(field_name)
            new_name = getattr(self, field_name).name

            if old_name and old_name != new_name:
                transaction.on_commit(
                    lambda name=old_name: _delete_if_unreferenced(
                        material_storage, name
                    )
                )

    def delete(self, *args, **kwargs):
        file_names = [
            self.pdf_file.name,
            self.video_file.name,
        ]

        result = super().delete(*args, **kwargs)

        for name in file_names:
            if name:
                transaction.on_commit(
                    lambda file_name=name: _delete_if_unreferenced(
                        material_storage, file_name
                    )
                )

        return result

    @property
    def video_embed_url(self):
        if not self.video_url:
            return ""

        from .validators import youtube_embed_url

        return youtube_embed_url(self.video_url)

    @property
    def department(self):
        return self.subject.department

    def __str__(self):
        return self.title
