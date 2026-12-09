
import os
import re
import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "nimma_guru.settings")
django.setup()

from django.db import transaction
from courses.models import Course
from materials.models import StudyMaterial

# Review these links before enabling writes.
# Only add courses that don't already have a video lesson.
VIDEO_URLS = {
    "Advanced Data Structures": "https://www.youtube.com/watch?v=RBSGKlAvoiM",
    "Java Application Development": "https://www.youtube.com/watch?v=xk4_1vDrzzo",
    "Full Stack Development": "https://www.youtube.com/watch?v=nu_pCVPKzTk",
    "Mobile Application Development": "https://www.youtube.com/watch?v=fis26HvvDII",
    "Applied Machine Learning": "https://www.youtube.com/watch?v=i_LwzRVP7bg",
    "Cloud Application Development": "https://www.youtube.com/watch?v=RLd_XTyt-w8",
}

# Keep False for the first run.
APPLY_CHANGES = False


def valid_youtube_url(url):
    return bool(re.fullmatch(
        r"https://www\.youtube\.com/watch\?v=[A-Za-z0-9_-]{11}",
        url,
    ))


with transaction.atomic():
    for title, url in VIDEO_URLS.items():
        if not valid_youtube_url(url):
            print(f"INVALID URL: {title}: {url}")
            continue

        course = Course.objects.filter(title__iexact=title).first()
        if course is None:
            print(f"COURSE NOT FOUND: {title}")
            continue

        existing = StudyMaterial.objects.filter(course=course).filter(
            video_url__isnull=False
        ).exclude(video_url="").exists()

        if existing:
            print(f"SKIP — course already has a video URL: {title}")
            continue

        material_title = f"{course.title} - YouTube Video Lesson"

        duplicate = StudyMaterial.objects.filter(
            course=course,
            title=material_title,
        ).exists()

        if duplicate:
            print(f"SKIP — matching record already exists: {title}")
            continue

        print(f"{'ADD' if APPLY_CHANGES else 'PREVIEW'}: {title} -> {url}")

        if APPLY_CHANGES:
            StudyMaterial.objects.create(
                course=course,
                title=material_title,
                material_type="video",
                video_url=url,
            )

    if not APPLY_CHANGES:
        transaction.set_rollback(True)

print("Finished. Existing PDF records were not modified.")
