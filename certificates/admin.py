from django.contrib import admin

from .models import Certificate


@admin.register(Certificate)
class CertificateAdmin(admin.ModelAdmin):
    list_display = (
        "certificate_id",
        "certificate_type",
        "student",
        "achievement_name",
        "status",
        "issue_date",
    )
    list_filter = ("certificate_type", "status", "issue_date")
    search_fields = ("certificate_id", "student_name", "student__username", "achievement_name")
    readonly_fields = (
        "certificate_id",
        "certificate_type",
        "student",
        "course",
        "examination",
        "attempt",
        "student_name",
        "achievement_name",
        "marks_obtained",
        "total_marks",
        "percentage",
        "issue_date",
        "status",
        "pdf",
        "generation_error",
        "revoked_by",
        "revoked_at",
        "revocation_reason",
        "created_at",
    )

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
