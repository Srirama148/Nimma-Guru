from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from django.contrib import messages

from .services import update_teacher_approval
from .models import User


@admin.register(User)
class CustomUserAdmin(UserAdmin):
	fieldsets = UserAdmin.fieldsets + (
		("Platform access", {"fields": ("role", "teacher_status")}),
		("Profile details", {"fields": ("phone_number", "department", "semester", "qualification", "profile_picture")}),
	)
	add_fieldsets = UserAdmin.add_fieldsets + (
		("Platform access", {"fields": ("role", "teacher_status")}),
	)
	list_display = (
		"username",
		"email",
		"first_name",
		"last_name",
		"role",
		"teacher_status",
		"is_staff",
		"is_active",
	)
	list_filter = ("role", "teacher_status", "is_staff", "is_active")
	search_fields = ("username", "email", "first_name", "last_name", "department", "qualification")
	actions = ("approve_teachers", "reject_teachers")

	@admin.action(description="Approve selected teacher applications", permissions=["change"])
	def approve_teachers(self, request, queryset):
		count = update_teacher_approval(queryset, User.TeacherStatus.APPROVED)
		self.message_user(request, f"Approved {count} teacher application(s).", messages.SUCCESS)

	@admin.action(description="Reject selected teacher applications", permissions=["change"])
	def reject_teachers(self, request, queryset):
		count = update_teacher_approval(queryset, User.TeacherStatus.REJECTED)
		self.message_user(request, f"Rejected {count} teacher application(s).", messages.WARNING)
