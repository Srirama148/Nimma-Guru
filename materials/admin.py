
from django.contrib import admin, messages
from django.db import models

from .forms import PrivateClearableFileInput
from .models import StudyMaterial


@admin.register(StudyMaterial)
class StudyMaterialAdmin(admin.ModelAdmin):
    list_display = (
        "title",
        "course",
        "subject",
        "semester",
        "order",
        "material_type",
        "uploaded_by",
        "resource_summary",
        "status",
        "download_count",
        "created_at",
    )

    list_filter = (
        "subject",
        "semester",
        "order",
        "material_type",
        "status",
    )

    search_fields = (
        "title",
        "description",
        "course__title",
        "uploaded_by__username",
    )

    list_select_related = (
        "course",
        "subject",
        "uploaded_by",
    )

    readonly_fields = (
        "file_size",
        "download_count",
        "created_at",
        "updated_at",
        "resource_summary",
    )

    fields = (
        "title",
        "description",
        "course",
        "subject",
        "semester",
        "order",
        "uploaded_by",
        "material_type",
        "pdf_file",
        "video_url",
        "video_file",
        "status",
        "resource_summary",
        "file_size",
        "download_count",
        "created_at",
        "updated_at",
    )

    actions = (
        "publish_materials",
        "unpublish_materials",
    )

    formfield_overrides = {
        models.FileField: {
            "widget": PrivateClearableFileInput,
        },
    }

    @admin.display(description="Available resources")
    def resource_summary(self, obj):
        if not obj:
            return "Save a PDF, video URL, or MP4."

        resources = []

        if obj.pdf_file:
            resources.append("PDF")

        if obj.video_url:
            resources.append("Video URL")

        if obj.video_file:
            resources.append("MP4")

        return ", ".join(resources) if resources else "No resources"

    @admin.action(
        description="Publish selected materials",
        permissions=("change",),
    )
    def publish_materials(self, request, queryset):
        updated = 0
        for material in queryset.iterator():
            material.status = StudyMaterial.Status.PUBLISHED
            material.save(update_fields=("status", "updated_at"))
            updated += 1
        self.message_user(
            request,
            f"Published {updated} material(s).",
            messages.SUCCESS,
        )

    @admin.action(
        description="Unpublish selected materials",
        permissions=("change",),
    )
    def unpublish_materials(self, request, queryset):
        updated = 0
        for material in queryset.iterator():
            material.status = StudyMaterial.Status.DRAFT
            material.save(update_fields=("status", "updated_at"))
            updated += 1
        self.message_user(
            request,
            f"Unpublished {updated} material(s).",
            messages.WARNING,
        )

    def delete_queryset(self, request, queryset):
        for material in queryset.iterator():
            material.delete()
