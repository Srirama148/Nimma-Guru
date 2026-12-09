from django.db.models.signals import post_delete, post_save, pre_save
from django.dispatch import receiver

from materials.models import StudyMaterial

from .models import Enrollment, LessonProgress


@receiver(pre_save, sender=StudyMaterial)
def remember_material_curriculum_state(sender, instance, **kwargs):
    if instance.pk:
        instance._previous_curriculum_state = sender.objects.filter(pk=instance.pk).values(
            "course_id", "status",
        ).first()
    else:
        instance._previous_curriculum_state = None


@receiver(post_save, sender=StudyMaterial)
def refresh_enrollments_for_material_change(sender, instance, created, **kwargs):
    previous = getattr(instance, "_previous_curriculum_state", None)
    previous_was_published = previous and previous["status"] == StudyMaterial.Status.PUBLISHED
    currently_published = instance.status == StudyMaterial.Status.PUBLISHED
    if currently_published or previous_was_published:
        Enrollment.sync_course_statuses(instance.course_id)
        if previous and previous["course_id"] != instance.course_id:
            Enrollment.sync_course_statuses(previous["course_id"])


@receiver(post_delete, sender=StudyMaterial)
def refresh_enrollments_after_material_delete(sender, instance, **kwargs):
    if instance.status == StudyMaterial.Status.PUBLISHED:
        Enrollment.sync_course_statuses(instance.course_id)


@receiver(post_save, sender=LessonProgress)
def refresh_enrollment_after_progress_change(sender, instance, **kwargs):
    instance.enrollment.refresh_completion_status()
    from certificates.services import issue_course_certificate

    issue_course_certificate(instance.enrollment)


@receiver(post_delete, sender=LessonProgress)
def refresh_enrollment_after_progress_delete(sender, instance, **kwargs):
    instance.enrollment.refresh_completion_status()