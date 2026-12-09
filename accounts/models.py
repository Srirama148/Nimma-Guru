from django.contrib.auth.models import AbstractUser
from django.core.exceptions import ValidationError
from django.db import models
from django.core.validators import FileExtensionValidator, RegexValidator


def validate_profile_image_size(image):
	if image.size > 5 * 1024 * 1024:
		raise ValidationError("Profile images must be 5 MB or smaller.")


class User(AbstractUser):
	class Role(models.TextChoices):
		STUDENT = "student", "Student"
		TEACHER = "teacher", "Teacher"
		ADMIN = "admin", "Admin"

	class TeacherStatus(models.TextChoices):
		NOT_APPLICABLE = "", "Not applicable"
		PENDING = "pending", "Pending approval"
		APPROVED = "approved", "Approved"
		REJECTED = "rejected", "Rejected"

	role = models.CharField(
		max_length=10,
		choices=Role.choices,
		default=Role.STUDENT,
	)
	teacher_status = models.CharField(
		max_length=10,
		choices=TeacherStatus.choices,
		blank=True,
		default=TeacherStatus.NOT_APPLICABLE,
	)
	phone_number = models.CharField(
		max_length=20,
		blank=True,
		validators=[RegexValidator(r"^[0-9+()\-\s]{7,20}$", "Enter a valid phone number.")],
	)
	department = models.CharField(max_length=100, blank=True)
	semester = models.CharField(max_length=30, blank=True)
	qualification = models.CharField(max_length=150, blank=True)
	profile_picture = models.ImageField(
		upload_to="profiles/",
		blank=True,
		validators=[
			FileExtensionValidator(allowed_extensions=["jpg", "jpeg", "png", "webp"]),
			validate_profile_image_size,
		],
	)

	def __str__(self):
		return self.username
