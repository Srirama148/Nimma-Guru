from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404

from accounts.decorators import has_admin_access

from .models import StudyMaterial


def can_manage_material(user, material):
	return has_admin_access(user) or material.course.teacher_id == user.pk


def get_accessible_material(user, pk):
	material = get_object_or_404(
		StudyMaterial.objects.select_related(
			"course", "subject", "uploaded_by", "course__teacher",
		),
		pk=pk,
	)
	if (
		material.status != StudyMaterial.Status.PUBLISHED
		and not can_manage_material(user, material)
	):
		raise PermissionDenied
	return material
