from django.contrib import admin, messages

from .models import Course, CourseCategory, Subject


@admin.register(Course)
class CourseAdmin(admin.ModelAdmin):
	list_display = ("title", "category", "subject", "teacher", "status", "created_at")
	list_filter = ("category", "subject__semester", "status", "difficulty_level")
	search_fields = ("title", "description", "teacher__username", "teacher__email", "subject__name")
	readonly_fields = ("slug", "created_at", "updated_at")
	list_select_related = ("category", "subject", "teacher")
	actions = ("publish_courses", "archive_courses")

	@admin.action(description="Publish selected courses", permissions=("change",))
	def publish_courses(self, request, queryset):
		updated = queryset.update(status=Course.Status.PUBLISHED)
		self.message_user(request, f"Published {updated} course(s).", messages.SUCCESS)

	@admin.action(description="Archive selected courses", permissions=("change",))
	def archive_courses(self, request, queryset):
		updated = queryset.update(status=Course.Status.ARCHIVED)
		self.message_user(request, f"Archived {updated} course(s).", messages.WARNING)


@admin.register(CourseCategory)
class CourseCategoryAdmin(admin.ModelAdmin):
	list_display = ("name", "slug", "created_at")
	search_fields = ("name", "description")
	readonly_fields = ("slug", "created_at")


@admin.register(Subject)
class SubjectAdmin(admin.ModelAdmin):
	list_display = ("name", "subject_code", "department", "semester", "created_at")
	list_filter = ("department", "semester")
	search_fields = ("name", "subject_code", "department")
	readonly_fields = ("created_at",)
