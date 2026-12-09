
import os
import re
import shutil
from concurrent.futures import ThreadPoolExecutor, as_completed

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "nimma_guru.settings")

import django
django.setup()

from django.conf import settings
from django.db import transaction
from yt_dlp import YoutubeDL
from courses.models import Course
from materials.models import StudyMaterial

# Preview first. Change to True only after reviewing the results.
APPLY_CHANGES = True  # Set to True to apply changes to the database.
WORKERS = 6

def clean_title(title):
    return re.sub(r"\s*-\s*Fundamentals\s*$", "", title).strip()

def find_video(course):
    title = clean_title(course.title)
    query = f"{title} course tutorial lecture"

    options = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": True,
        "skip_download": True,
        "ignoreerrors": True,
        "socket_timeout": 15,
    }

    try:
        with YoutubeDL(options) as ydl:
            result = ydl.extract_info(
                f"ytsearch5:{query}", download=False
            )

        entries = (result or {}).get("entries") or []
        entries = [e for e in entries if e and e.get("id")]

        if not entries:
            return course.pk, title, None, "No search results"

        # Prefer titles sharing meaningful words with the course title.
        words = {
            w.lower() for w in re.findall(r"[a-zA-Z]+", title)
            if len(w) > 2
        }

        def score(entry):
            video_title = (entry.get("title") or "").lower()
            return sum(word in video_title for word in words)

        best = max(entries, key=score)
        url = f"https://www.youtube.com/watch?v={best['id']}"

        return course.pk, title, url, best.get("title", "")
    except Exception as exc:
        return course.pk, title, None, str(exc)

courses = list(Course.objects.all().order_by("id"))
results = []

print(f"Searching YouTube for {len(courses)} courses...")

with ThreadPoolExecutor(max_workers=WORKERS) as pool:
    futures = [pool.submit(find_video, c) for c in courses]
    for future in as_completed(futures):
        results.append(future.result())

results.sort(key=lambda row: row[0])

# Preview every proposed match before writing anything.
for course_id, title, url, detail in results:
    status = url or "SKIP"
    print(f"{course_id}: {title} | {status} | {detail}")

if not APPLY_CHANGES:
    print("\nPREVIEW ONLY. Nothing was changed.")
    print("Review the URLs, then set APPLY_CHANGES = True.")
    raise SystemExit(0)

db_name = settings.DATABASES["default"]["NAME"]
if str(db_name) != ":memory:" and os.path.isfile(db_name):
    backup = str(db_name) + ".before_bulk_video_urls.bak"
    shutil.copy2(db_name, backup)
    print(f"Database backup: {backup}")

updated = 0
skipped = 0

with transaction.atomic():
    for course_id, title, url, detail in results:
        if not url:
            skipped += 1
            continue

        course = Course.objects.get(pk=course_id)
        material = (
            StudyMaterial.objects.filter(course=course)
            .order_by("id")
            .first()
        )

        if material is None:
            print(f"SKIPPED {course_id}: no existing material record")
            skipped += 1
            continue

        # Change only these two fields. PDF file/path is untouched.
        course.title = title
        course.save(update_fields=["title"])

        material.video_url = url
        material.save(update_fields=["video_url"])
        updated += 1

print(f"\nFinished. Updated: {updated}; skipped: {skipped}.")
print("Existing PDF files and pdf_file fields were not changed.")
