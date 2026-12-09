from django.core.exceptions import ValidationError

from .models import User


def update_teacher_approval(queryset, status):
	allowed_statuses = {
		User.TeacherStatus.APPROVED,
		User.TeacherStatus.REJECTED,
	}
	if status not in allowed_statuses:
		raise ValidationError("Choose an allowed teacher approval status.")
	return queryset.filter(role=User.Role.TEACHER).update(teacher_status=status)