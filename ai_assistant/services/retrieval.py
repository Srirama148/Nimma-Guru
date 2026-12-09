
import hashlib
import math
import re
from collections import Counter

from django.conf import settings
from django.db import transaction

from accounts.decorators import has_admin_access
from accounts.models import User
from courses.models import Course, Enrollment
from materials.models import StudyMaterial

from ..models import DocumentChunk
from .exceptions import AIServiceError
from .pdf_processor import chunk_pdf, extract_pdf_text


STOP_WORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "how",
    "in", "is", "it", "of", "on", "or", "that", "the", "this", "to", "was",
    "what", "when", "where", "which", "who", "why", "with",
}


def permitted_courses(user):
    if (
        not getattr(user, "is_authenticated", False)
        or not getattr(user, "is_active", False)
    ):
        return Course.objects.none()

    courses = Course.objects.filter(status=Course.Status.PUBLISHED)

    if has_admin_access(user):
        return courses

    if user.role == User.Role.STUDENT:
        return courses.filter(
            enrollments__student=user,
            enrollments__status__in=(
                Enrollment.Status.ACTIVE,
                Enrollment.Status.COMPLETED,
            ),
        ).distinct()

    if user.role == User.Role.TEACHER:
        if user.teacher_status != User.TeacherStatus.APPROVED:
            return Course.objects.none()

        return courses.filter(teacher=user)

    return Course.objects.none()


def authorized_pdf_materials(user, course_id):
    if not permitted_courses(user).filter(pk=course_id).exists():
        return StudyMaterial.objects.none()

    return StudyMaterial.objects.filter(
        course_id=course_id,
        status=StudyMaterial.Status.PUBLISHED,
        material_type=StudyMaterial.MaterialType.PDF,
        pdf_file__gt="",
        course__status=Course.Status.PUBLISHED,
    ).select_related(
        "course",
        "subject",
    ).order_by(
        "title",
        "pk",
    )


def _source_fingerprint(material):
    field = material.pdf_file
    updated = material.updated_at.isoformat() if material.updated_at else ""

    value = f"{field.name}\0{field.size}\0{updated}"

    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def ensure_material_indexed(material):
    if (
        material.status != StudyMaterial.Status.PUBLISHED
        or material.material_type != StudyMaterial.MaterialType.PDF
        or not material.pdf_file
    ):
        raise AIServiceError(
            "Only published PDF study materials can be indexed.",
            category="invalid_material",
        )

    fingerprint = _source_fingerprint(material)

    existing = DocumentChunk.objects.filter(
        study_material=material,
    )

    if (
        existing.exists()
        and existing.filter(
            source_fingerprint=fingerprint,
        ).count() == existing.count()
    ):
        return

    document = extract_pdf_text(material)
    chunks = chunk_pdf(document)

    if not chunks:
        raise AIServiceError(
            "No readable text was found in this study material.",
            category="empty_context",
        )

    rows = []
    index_by_page = Counter()

    for chunk in chunks:
        index = index_by_page[chunk.page_start]
        index_by_page[chunk.page_start] += 1

        rows.append(
            DocumentChunk(
                study_material=material,
                page_number=chunk.page_start,
                chunk_index=index,
                text=chunk.text,
                content_hash=hashlib.sha256(
                    chunk.text.encode("utf-8")
                ).hexdigest(),
                source_fingerprint=fingerprint,
            )
        )

    with transaction.atomic():
        DocumentChunk.objects.filter(
            study_material=material,
        ).delete()

        DocumentChunk.objects.bulk_create(
            rows,
            batch_size=200,
        )


def retrieve_relevant_chunks(
    user,
    course_id,
    question,
    *,
    material_id=None,
    top_k=None,
):
    materials = authorized_pdf_materials(user, course_id)

    if not materials.exists():
        raise AIServiceError(
            "No published PDF materials are available in this course.",
            category="missing_context",
        )

    if material_id is not None:
        materials = materials.filter(pk=material_id)

        if not materials.exists():
            raise AIServiceError(
                "The selected PDF is not available in this course.",
                category="invalid_material",
            )

    for material in materials:
        ensure_material_indexed(material)

    chunks = list(
        DocumentChunk.objects.filter(
            study_material__in=materials,
        ).select_related(
            "study_material",
        )
    )

    ranked = rank_chunks(question, chunks)

    top_k = top_k or getattr(settings, "AI_RAG_TOP_K", 5)

    selected = [
        chunk
        for score, chunk in ranked
        if score > 0
    ][:top_k]

    if not selected:
        raise AIServiceError(
            "The available study materials do not contain enough relevant text to answer this question.",
            category="missing_context",
        )

    return selected


def rank_chunks(question, chunks):
    query_terms = _terms(question)

    if not query_terms:
        return []

    term_frequency = []
    document_frequency = Counter()

    for chunk in chunks:
        frequencies = Counter(_terms(chunk.text))
        term_frequency.append(frequencies)
        document_frequency.update(set(frequencies) & query_terms)

    total = len(chunks)
    ranked = []

    for chunk, frequencies in zip(chunks, term_frequency):
        score = 0.0

        for term in query_terms:
            count = frequencies.get(term, 0)

            if count:
                inverse_frequency = math.log(
                    1 + total / (1 + document_frequency[term])
                )

                score += (
                    (1 + math.log(count)) * inverse_frequency
                )

        if score:
            ranked.append((score, chunk))

    
    return sorted(
        ranked,
        key=lambda item: (
            -item[0],
            getattr(item[1], "study_material_id", 0),
            getattr(
                item[1],
                "page_number",
                getattr(item[1], "page_start", 0),
            ),
            getattr(item[1], "chunk_index", 0),
        ),
    )


def _terms(text):
    return {
        term
        for term in re.findall(r"[a-z0-9]{2,}", text.casefold())
        if term not in STOP_WORDS
    }
