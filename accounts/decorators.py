from functools import wraps

from django.conf import settings
from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied

from .models import User


def has_admin_access(user):
	return user.is_active and user.is_staff and (
		user.is_superuser or user.has_perm("accounts.view_user")
	)


def role_required(role):
	def decorator(view_func):
		@wraps(view_func)
		def wrapped_view(request, *args, **kwargs):
			if not request.user.is_authenticated:
				return redirect_to_login(request.get_full_path(), settings.LOGIN_URL)

			if role == User.Role.ADMIN:
				allowed = has_admin_access(request.user)
			else:
				allowed = request.user.is_active and request.user.role == role
				if role == User.Role.TEACHER:
					allowed = allowed and request.user.teacher_status == User.TeacherStatus.APPROVED

			if not allowed:
				raise PermissionDenied
			return view_func(request, *args, **kwargs)

		return wrapped_view

	return decorator