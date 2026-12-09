from django.db.models import Count, Q

from materials.models import StudyMaterial


def with_progress(enrollments):
    return enrollments.annotate(
        available_lessons_count=Count(
            "course__study_materials",
            filter=Q(course__study_materials__status=StudyMaterial.Status.PUBLISHED),
            distinct=True,
        ),
        completed_lessons_count=Count(
            "lesson_progress__lesson",
            filter=Q(
                lesson_progress__is_completed=True,
                lesson_progress__lesson__status=StudyMaterial.Status.PUBLISHED,
            ),
            distinct=True,
        ),
    )


def completed_lesson_ids(enrollment, lessons):
    if not enrollment:
        return set()
    return set(enrollment.lesson_progress.filter(
        is_completed=True,
        lesson__in=lessons,
    ).values_list("lesson_id", flat=True))