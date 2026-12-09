
import os
import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "nimma_guru.settings")
django.setup()

from django.db import transaction
from courses.models import Course
from materials.models import StudyMaterial

# First run as preview. Change to True only after reviewing.
APPLY_CHANGES = True  # Set to True to apply changes to the database.

type_field = StudyMaterial._meta.get_field("material_type")
type_choices = dict(type_field.choices)

print("Material type choices:", type_choices)

if "video" not in type_choices:
    raise ValueError(
        "The model has no 'video' material_type choice. "
        "Check the model choices before continuing."
    )

created = 0
already_separate = 0
missing_url = []
errors = []

with transaction.atomic():
    for course in Course.objects.all().order_by("id"):
        materials = list(
            StudyMaterial.objects.filter(course=course).order_by("id")
        )

        # Find URLs attached to any existing material.
        url_sources = [
            m for m in materials
            if m.video_url and m.video_url.strip()
        ]

        # Prefer a URL from a non-video record, such as a PDF record.
        source = next(
            (
                m for m in url_sources
                if m.material_type != "video"
            ),
            None,
        )

        # If no non-video source exists, use an existing video record.
        if source is None and url_sources:
            source = url_sources[0]

        if source is None:
            missing_url.append((course.id, course.title))
            print(f"MISSING URL {course.id}: {course.title}")
            continue

        url = source.video_url.strip()

        # Check for a video record with this URL for THIS course.
        existing_video = StudyMaterial.objects.filter(
            course=course,
            material_type="video",
            video_url=url,
        ).first()

        if existing_video:
            print(
                f"EXISTS {course.id}: {course.title} "
                f"(video record {existing_video.pk})"
            )
            already_separate += 1
            video = existing_video

        else:
            print(
                f"CREATE video for {course.id}: "
                f"{course.title} -> {url}"
            )

            if APPLY_CHANGES:
                video = StudyMaterial(
                    title=f"{course.title} - Video",
                    description=source.description,
                    course=course,
                    subject=source.subject,
                    semester=source.semester,
                    uploaded_by=source.uploaded_by,
                    material_type="video",
                    pdf_file="",
                    video_file="",
                    video_url=url,
                    status=source.status,
                    file_size=0,
                    download_count=0,
                )
                video.save()
                created += 1
            else:
                # Preview only; don't change the database.
                continue

        # Clear the URL from non-video records only after the
        # separate video record exists or has been saved.
        if APPLY_CHANGES:
            for material in materials:
                if (
                    material.material_type != "video"
                    and material.video_url
                    and material.video_url.strip() == url
                ):
                    print(
                        f"  Clear URL from non-video record "
                        f"{material.pk}"
                    )
                    material.video_url = ""
                    material.save(update_fields=["video_url"])

    if not APPLY_CHANGES:
        transaction.set_rollback(True)

print("\nSUMMARY")
print("New video records:", created)
print("Courses already having separate video records:", already_separate)
print("Courses without URLs:", missing_url)
print("Errors:", errors)

if not APPLY_CHANGES:
    print("\nPREVIEW ONLY: no database changes were made.")
else:
    print("\nBatch finished.")
