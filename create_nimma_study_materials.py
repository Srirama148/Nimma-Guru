"""
Nimma_Guru bulk study-material generator
Run from the folder containing manage.py:
    python manage.py shell < create_nimma_study_materials.py

What it does:
- Reads every Course already in your Django database.
- Creates a course-specific PDF notes file and a video-lesson narration script (.txt).
- Creates Draft StudyMaterial records for the PDFs.
- Saves PDFs into MEDIA_ROOT/study_materials/notes/ and scripts into
  MEDIA_ROOT/study_materials/video_scripts/.
- Does not create fake video files or fake video URLs.
- Safe to rerun: skips a notes record when it finds one with the same title and course.

Before running:
    pip install reportlab

IMPORTANT:
If your StudyMaterial model is not in courses.models, adjust the import below.
The script expects the fields described in the setup guide. If your field names differ,
edit the clearly marked FIELD MAPPING section.
"""
import os
import re
from io import BytesIO
from pathlib import Path

import django
from django.conf import settings
from django.core.files.base import ContentFile
from django.utils.text import slugify

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import cm
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, PageBreak, Table, TableStyle,
    KeepTogether
)

# FIELD MAPPING: change this import if StudyMaterial lives in another app.
from courses.models import Course
from materials.models import StudyMaterial

# Use Django's configured settings when run through `python manage.py shell`.
# If you instead run this as a standalone script, set DJANGO_SETTINGS_MODULE first.
if not settings.configured:
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "nimma_guru.settings")
    django.setup()

def clean(value):
    return re.sub(r"\s+", " ", str(value or "")).strip()

def get_field_value(obj, *names, default=""):
    for name in names:
        try:
            value = getattr(obj, name)
            if value is not None and value != "":
                return value
        except Exception:
            pass
    return default

def choice_value(model, field_name, candidates, fallback):
    """Return a real stored choice value where possible, not just its display label."""
    try:
        field = model._meta.get_field(field_name)
        choices = list(field.choices or [])
        for stored, label in choices:
            for candidate in candidates:
                if str(stored).lower() == candidate.lower() or str(label).lower() == candidate.lower():
                    return stored
        # Some projects store title-case values without choices.
        if choices:
            return choices[0][0]
    except Exception:
        pass
    return fallback

def safe_slug(value):
    return slugify(value)[:90] or "course"

def course_context(course):
    title = clean(get_field_value(course, "title", "name", default="Course"))
    description = clean(get_field_value(course, "description", "overview", default=""))
    subject_obj = get_field_value(course, "subject", default=None)
    subject = clean(get_field_value(subject_obj, "name", "title", default=""))
    subject_code = clean(get_field_value(subject_obj, "subject_code", "code", default=""))
    department = clean(get_field_value(subject_obj, "department", default=""))
    semester = clean(get_field_value(subject_obj, "semester", default=""))
    level = clean(get_field_value(course, "difficulty_level", "level", default="Fundamentals"))
    return {
        "title": title, "description": description, "subject": subject,
        "subject_code": subject_code, "department": department,
        "semester": semester, "level": level,
    }

def topic_terms(ctx):
    text = " ".join([ctx["title"], ctx["subject"], ctx["description"]]).lower()
    groups = [
        (("python", "programming", "java", "c++", "coding", "software development"),
         ["problem decomposition", "variables and data types", "control flow", "functions and modularity", "testing and debugging"]),
        (("database", "sql", "data management"),
         ["data models and schemas", "relational tables and keys", "query design", "normalization and integrity", "transactions and security"]),
        (("machine learning", "artificial intelligence", "ai", "data analytics", "analytics"),
         ["problem framing and data requirements", "data cleaning and exploration", "features and representations", "model or analysis selection", "evaluation and interpretation"]),
        (("network", "cloud", "cyber", "security", "computer systems"),
         ["system architecture", "protocols and interfaces", "identity and access control", "reliability and monitoring", "risk and threat analysis"]),
        (("management", "marketing", "human resource", "entrepreneurship", "business", "finance", "accounting"),
         ["business problem and stakeholders", "planning and objectives", "resource and budget decisions", "performance measures", "ethics and communication"]),
        (("pharmacy", "pharmacology", "pharmaceutics", "drug", "clinical"),
         ["scientific and clinical foundations", "drug or formulation principles", "quality and safety considerations", "regulatory and ethical context", "case-based application"]),
        (("civil", "structural", "construction", "surveying", "geotechnical"),
         ["engineering requirements and site context", "materials and properties", "design assumptions and calculations", "codes, safety and sustainability", "inspection and quality control"]),
        (("mechanical", "thermodynamics", "manufacturing", "machine", "automobile"),
         ["physical principles and system boundaries", "materials and component behaviour", "design calculations", "manufacturing or operating constraints", "testing and maintenance"]),
        (("electrical", "electronics", "circuit", "communication", "signal"),
         ["fundamental quantities and laws", "circuit or system models", "analysis and measurement", "design trade-offs", "fault finding and safety"]),
        (("chemistry", "chemical", "biochemistry", "biology", "biotechnology", "microbiology"),
         ["core scientific concepts", "structure, function and mechanisms", "laboratory methods and controls", "data interpretation", "biosafety, ethics and applications"]),
        (("research", "dissertation", "project", "methodology", "innovation"),
         ["problem statement and objectives", "literature review and gap analysis", "method and evidence plan", "analysis, validation and limitations", "reporting, citations and reproducibility"]),
    ]
    for keywords, topics in groups:
        if any(k in text for k in keywords):
            return topics
    return ["key concepts and terminology", "underlying principles and models",
            "methods, tools and procedures", "applications and worked examples",
            "evaluation, limitations and best practices"]

def build_pdf(ctx, path):
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(name="CoverTitle", parent=styles["Title"], alignment=TA_CENTER,
                              textColor=colors.HexColor("#17365D"), fontSize=20, leading=25, spaceAfter=16))
    styles.add(ParagraphStyle(name="Section", parent=styles["Heading2"], textColor=colors.HexColor("#17365D"),
                              spaceBefore=10, spaceAfter=6))
    styles.add(ParagraphStyle(name="SmallText", parent=styles["BodyText"], fontSize=9, leading=13))
    doc = SimpleDocTemplate(str(path), pagesize=A4, rightMargin=2*cm, leftMargin=2*cm,
                            topMargin=1.8*cm, bottomMargin=1.8*cm)
    story = []
    story.append(Spacer(1, 1.2*cm))
    story.append(Paragraph("NIMMA_GURU", styles["CoverTitle"]))
    story.append(Paragraph(ctx["title"], styles["Title"]))
    metadata = []
    if ctx["subject"]: metadata.append(["Subject", ctx["subject"]])
    if ctx["subject_code"]: metadata.append(["Subject code", ctx["subject_code"]])
    if ctx["department"]: metadata.append(["Department", ctx["department"]])
    if ctx["semester"]: metadata.append(["Semester", str(ctx["semester"])])
    metadata.append(["Level", ctx["level"]])
    if metadata:
        table = Table(metadata, colWidths=[4*cm, 11*cm])
        table.setStyle(TableStyle([
            ("BACKGROUND", (0,0), (0,-1), colors.HexColor("#EAF0F7")),
            ("TEXTCOLOR", (0,0), (-1,-1), colors.HexColor("#222222")),
            ("GRID", (0,0), (-1,-1), 0.4, colors.HexColor("#C7D1DE")),
            ("FONTNAME", (0,0), (-1,-1), "Helvetica"),
            ("FONTSIZE", (0,0), (-1,-1), 9),
            ("VALIGN", (0,0), (-1,-1), "TOP"),
            ("LEFTPADDING", (0,0), (-1,-1), 8),
            ("RIGHTPADDING", (0,0), (-1,-1), 8),
            ("TOPPADDING", (0,0), (-1,-1), 6),
            ("BOTTOMPADDING", (0,0), (-1,-1), 6),
        ]))
        story.extend([Spacer(1, 0.5*cm), table])
    story.extend([Spacer(1, 0.8*cm),
                  Paragraph("How to use these notes", styles["Section"]),
                  Paragraph("Use this guide as a structured starting point for revision. Work through each topic, add lecture-specific definitions and examples from your faculty, and verify calculations, standards, or clinical/regulatory guidance against your prescribed textbook and current official references.", styles["BodyText"])])
    if ctx["description"]:
        story.extend([Paragraph("Course overview", styles["Section"]), Paragraph(ctx["description"], styles["BodyText"])])
    story.extend([Paragraph("Learning outcomes", styles["Section"])])
    outcomes = [
        f"Explain the central concepts and vocabulary used in {ctx['title']}.",
        "Choose suitable methods or tools for a stated problem and justify the choice.",
        "Apply the ideas to a practical example and show the reasoning step by step.",
        "Interpret results, identify limitations, and communicate conclusions clearly.",
    ]
    for item in outcomes:
        story.append(Paragraph("• " + item, styles["BodyText"]))
        story.append(Spacer(1, 3))
    topics = topic_terms(ctx)
    story.append(Paragraph("Core study units", styles["Section"]))
    for idx, topic in enumerate(topics, 1):
        story.append(Paragraph(f"{idx}. {topic.title()}", styles["Heading3"]))
        explanation = (
            f"Start by defining the important terms in {topic}. Write down the governing "
            "principles, assumptions, inputs, outputs, and situations where the method is appropriate. "
            "Create a one-page concept map linking this unit to the other units in the course."
        )
        story.append(Paragraph(explanation, styles["BodyText"]))
        story.append(Spacer(1, 5))
        story.append(Paragraph("<b>Practice task:</b> Select a representative problem from your class notes or textbook. State the objective, list the given information, explain the method, show each important step, and check whether the result is reasonable.", styles["SmallText"]))
        story.append(Spacer(1, 7))
    story.append(Paragraph("Worked-study framework", styles["Section"]))
    steps = [
        ("1. Define", "Restate the problem, identify constraints, and distinguish facts from assumptions."),
        ("2. Plan", "Select a method and explain why it fits the problem."),
        ("3. Apply", "Show the process in a sequence that another student can reproduce."),
        ("4. Check", "Check units, logic, boundary cases, data quality, safety, and possible errors."),
        ("5. Reflect", "Explain what the result means and what it does not establish."),
    ]
    for head, body in steps:
        story.append(Paragraph(f"<b>{head}:</b> {body}", styles["BodyText"]))
        story.append(Spacer(1, 4))
    story.append(Paragraph("Revision questions", styles["Section"]))
    questions = [
        f"Define five important terms related to {ctx['title']} and give an example for each.",
        "Compare two methods used in this subject. When would each method be preferable?",
        "Work through one representative problem and explain each step, including assumptions.",
        "Describe a common error or failure mode and how you would detect or prevent it.",
        "Apply one concept to a real-world case. What evidence would you need before reaching a conclusion?",
        "Summarize the most important safety, ethical, quality, or sustainability considerations relevant to the course.",
    ]
    for i, q in enumerate(questions, 1):
        story.append(Paragraph(f"{i}. {q}", styles["BodyText"]))
        story.append(Spacer(1, 4))
    story.append(Paragraph("Self-assessment checklist", styles["Section"]))
    for item in ["I can explain the key terms without copying a definition.",
                 "I can solve or analyse a representative problem independently.",
                 "I can explain why my chosen method is suitable.",
                 "I can check my result and state its limitations.",
                 "I have verified course-specific details with prescribed learning resources."]:
        story.append(Paragraph("☐ " + item, styles["BodyText"]))
        story.append(Spacer(1, 3))
    story.append(Spacer(1, 0.5*cm))
    story.append(Paragraph("Educational-use note: These generated notes are a study scaffold based on the course metadata available in Nimma_Guru. They are not a substitute for the official syllabus, instructor materials, prescribed references, or professional advice where applicable. Add department-specific facts, worked solutions, diagrams, and citations before publishing.", styles["SmallText"]))
    doc.build(story)

def make_video_script(ctx, output_path):
    topics = topic_terms(ctx)
    lines = [
        f"NIMMA_GURU VIDEO LESSON SCRIPT: {ctx['title']}",
        "=" * 72,
        f"Subject: {ctx['subject'] or 'Not specified'}",
        f"Department: {ctx['department'] or 'Not specified'}",
        f"Level: {ctx['level']}",
        "",
        "Suggested length: 8–12 minutes",
        "Format: instructor narration with title cards, diagrams, and worked examples",
        "",
        "OPENING (0:00–0:45)",
        f"Welcome. In this lesson we introduce {ctx['title']}. By the end, you should be able to explain the key ideas, apply a suitable method, and evaluate your result.",
        "",
        "LEARNING GOALS (0:45–1:15)",
        "Display the learning outcomes from the accompanying notes. Ask learners to keep one question in mind as they watch.",
        "",
        "MAIN EXPLANATION (1:15–6:30)",
    ]
    for i, topic in enumerate(topics, 1):
        lines += [
            f"{i}. {topic.title()}",
            f"Narration prompt: Define {topic} in plain language. Explain the core principle, state assumptions, and connect it to {ctx['title']}.",
            "Visual cue: show a labelled concept map or a short step-by-step diagram.",
            "Learner pause: ask the viewer to explain the idea in one sentence before continuing.",
            "",
        ]
    lines += [
        "WORKED EXAMPLE (6:30–8:30)",
        "Present one syllabus-aligned problem. State the goal and known information, explain the chosen method, work through the steps, then check the result. Use an example approved by the course instructor; do not invent regulatory, clinical, or engineering specifications.",
        "",
        "RECAP (8:30–9:30)",
        "Summarize three key takeaways. Point learners to the matching section in the PDF notes.",
        "",
        "CHECK FOR UNDERSTANDING (9:30–10:30)",
        "Ask: (1) What is the main concept? (2) Why is this method appropriate? (3) What is one limitation or common error?",
        "",
        "CLOSING",
        "Pause the video and answer the revision questions. Consult the official syllabus and prescribed references for course-specific details.",
        "",
        "PRODUCTION CHECKLIST",
        "- Replace prompts with verified instructor explanations and worked examples.",
        "- Add accessible captions and readable labels to all diagrams.",
        "- Cite any third-party images, datasets, or quotations.",
        "- Have the subject instructor review the lesson before publication.",
    ]
    output_path.write_text("\n".join(lines), encoding="utf-8")


def get_or_create_material(course, title, description, pdf_content, uploaded_by):
    lookup = {"course": course, "title": title}
    existing = StudyMaterial.objects.filter(**lookup).first()

    if existing:
        print(f"SKIP existing: {title}")
        return existing, False

    material = StudyMaterial()
    material.title = title
    material.description = description
    material.course = course

    # Assign the course subject and semester.
    subject_obj = get_field_value(course, "subject", default=None)

    if subject_obj is not None:
        material.subject = subject_obj

        semester = get_field_value(subject_obj, "semester", default=None)
        if semester not in (None, ""):
            material.semester = semester

    # Assign the required uploader.
    teacher = course.teacher

    if teacher is None:
        raise ValueError(
            f"Course '{course.title}' has no assigned teacher."
        )

    material.uploaded_by = teacher

    # Set the material type and status.
    material.material_type = choice_value(
        StudyMaterial, "material_type", ["PDF", "pdf"], "PDF"
    )

    material.status = choice_value(
        StudyMaterial, "status", ["Draft", "draft"], "Draft"
    )

    # Attach the PDF before saving because the model validates on save.
    material.pdf_file.save(
        pdf_content.name,
        pdf_content,
        save=False,
    )

    material.save()
    return material, True


def main():
    courses = Course.objects.select_related("subject").all().order_by("id")
    if not courses.exists():
        print("No Course records found. Add courses first, then rerun.")
        return
    uploaded_by = None
    try:
        from django.contrib.auth import get_user_model
        User = get_user_model()
        uploaded_by = User.objects.filter(is_superuser=True).first() or User.objects.filter(is_staff=True).first() or User.objects.first()
    except Exception:
        pass
    if uploaded_by is None:
        print("No user found. Create a Django admin user first, then rerun.")
        return
    notes_dir = Path(settings.MEDIA_ROOT) / "study_materials" / "notes"
    scripts_dir = Path(settings.MEDIA_ROOT) / "study_materials" / "video_scripts"
    notes_dir.mkdir(parents=True, exist_ok=True)
    scripts_dir.mkdir(parents=True, exist_ok=True)
    made = 0
    for course in courses:
        ctx = course_context(course)
        slug = safe_slug(ctx["title"])
        pdf_path = notes_dir / f"{course.pk}-{slug}-notes.pdf"
        build_pdf(ctx, pdf_path)
        title = f"{ctx['title']} — Study Notes"
        description = f"Generated draft study notes for {ctx['title']}. Review and enrich with syllabus-aligned examples before publishing."
        with open(pdf_path, "rb") as fh:
            content = ContentFile(fh.read(), name=pdf_path.name)
            _, created = get_or_create_material(course, title, description, content, course.teacher)
            made += int(created)
        script_path = scripts_dir / f"{course.pk}-{slug}-video-lesson-script.txt"
        make_video_script(ctx, script_path)
        print(f"CREATED/UPDATED FILES: {ctx['title']}")
    print(f"\nFinished. New PDF StudyMaterial records: {made}")
    print(f"PDF notes folder: {notes_dir}")
    print(f"Video narration scripts folder: {scripts_dir}")
    print("No actual video files were created. Record/render reviewed scripts to MP4, then attach those files to Video StudyMaterial records.")

main()
