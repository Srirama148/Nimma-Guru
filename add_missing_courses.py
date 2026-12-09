from courses.models import Course, Subject, CourseCategory
from accounts.models import User
from django.utils.text import slugify
from django.db import transaction

categories = {c.name: c for c in CourseCategory.objects.all()}
users = {u.username: u for u in User.objects.all()}

teacher_map = {
    "CSE": ["arjun_cse", "priya_cse"],
    "ISE": ["rahul_ise", "sneha_ise"],
    "ECE": ["kiran_ece", "divyas_ece"],
    "EEE": ["ananya_eee", "manoj_eee"],
    "MECH": ["vikram_mech", "pooja_mech"],
    "CIVIL": ["sandeep_cevil", "kavya_cevil"],
    "AIML": ["aditya_aiml", "meera_aiml"],
    "MBA": ["rohan_mba", "nisha_mba"],
    "MCA": ["abhishek", "aishwarya_mca"],
    "CHEM": ["naveen_chem", "shalini_chem"],
    "BIO": ["harish_bio", "ritu_bio"],
    "M.TECH": ["pranav_mtech", "deepa_mtech"],
    "B.PHARM": ["akash_bpharm", "swati_bharm"],
    "D.PHARM": ["lakshmi_dpharm", "abhishek"],
    "M.PHARM": ["neha_mpharm", "pranav_mtech"],
}

category_map = {
    "CSE": "Programming",
    "ISE": "Programming",
    "ECE": "Electronics",
    "EEE": "Electrical Engineering",
    "MECH": "Mechanical Engineering",
    "CIVIL": "Civil Engineering",
    "AIML": "Artificial Intelligence",
    "MBA": "Business Management",
    "MCA": "Programming",
    "CHEM": "Chemical Engineering",
    "BIO": "Biotechnology",
    "M.TECH": "Research",
    "B.PHARM": "Pharmacy",
    "D.PHARM": "Pharmacy",
    "M.PHARM": "Pharmacy",
}

# Validate teachers and categories before creating courses.
for dept, names in teacher_map.items():
    for username in names:
        if username not in users:
            raise ValueError(f"Teacher account not found: {username}")

for name in set(category_map.values()):
    if name not in categories:
        raise ValueError(f"Category not found: {name}")

def choose_category(subject):
    name = subject.name.lower()
    dept = subject.department

    if dept in ("B.PHARM", "D.PHARM", "M.PHARM"):
        return categories["Pharmacy"]
    if dept == "CIVIL":
        return categories["Civil Engineering"]
    if dept == "MECH":
        return categories["Mechanical Engineering"]
    if dept == "EEE":
        return categories["Electrical Engineering"]
    if dept == "ECE":
        return categories["Electronics"]
    if dept == "CHEM":
        return categories["Chemical Engineering"]
    if dept == "BIO":
        return categories["Biotechnology"]
    if dept == "MBA":
        return categories["Business Management"]
    if dept == "M.TECH":
        if any(k in name for k in ("data", "algorithm", "computing")):
            return categories["Data Science"]
        return categories["Research"]

    if dept in ("CSE", "ISE", "MCA", "AIML"):
        if any(k in name for k in ("database", "sql")):
            return categories["Database Management"]
        if any(k in name for k in ("network", "cybersecurity")):
            return categories["Networking"]
        if any(k in name for k in ("web", "full stack")):
            return categories["Web Development"]
        if any(k in name for k in (
            "machine learning", "deep learning", "artificial intelligence",
            "computer vision", "generative ai", "natural language",
            "python for ai"
        )):
            return categories["Artificial Intelligence"]
        if any(k in name for k in ("data analytics", "data science")):
            return categories["Data Science"]
        return categories["Programming"]

    raise ValueError(f"No category rule for department: {dept}")

with transaction.atomic():
    missing = list(
        Subject.objects.exclude(
            id__in=Course.objects.values_list("subject_id", flat=True)
        ).order_by("department", "subject_code")
    )

    print("Missing subjects found:", len(missing))

    dept_counts = {}
    created = 0

    for subject in missing:
        dept = subject.department
        names = teacher_map[dept]
        teacher_index = dept_counts.get(dept, 0) % len(names)
        teacher = users[names[teacher_index]]
        dept_counts[dept] = dept_counts.get(dept, 0) + 1

        title = f"{subject.name} - Fundamentals"
        base_slug = slugify(f"{subject.subject_code}-{title}")
        slug = base_slug
        suffix = 2

        while Course.objects.filter(slug=slug).exists():
            slug = f"{base_slug}-{suffix}"
            suffix += 1

        Course.objects.create(
            title=title,
            slug=slug,
            description=(
                f"Learn the essential concepts and practical applications "
                f"of {subject.name} for {dept} students."
            ),
            category=choose_category(subject),
            subject=subject,
            teacher=teacher,
            difficulty_level="beginner",
            duration="4 weeks",
            status="draft",
        )
        created += 1

print("New courses created:", created)
print("Total courses:", Course.objects.count())
print(
    "Subjects still missing courses:",
    Subject.objects.exclude(
        id__in=Course.objects.values_list("subject_id", flat=True)
    ).count()
)
