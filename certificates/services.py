import io
import ipaddress
import logging
import math
import os
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlsplit
from xml.sax.saxutils import escape

import qrcode
import reportlab
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.core.files.base import ContentFile
from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas
from reportlab.platypus import Paragraph
from reportlab.lib.styles import ParagraphStyle

from courses.models import Enrollment
from courses.progress import with_progress
from examinations.models import ExamAttempt, Examination

from .models import Certificate


logger = logging.getLogger(__name__)

SUBMITTED_STATUSES = (ExamAttempt.Status.SUBMITTED, ExamAttempt.Status.AUTO_SUBMITTED)
CERTIFICATE_PDF_DESIGN_VERSION = "luxury-v4"


def _full_name(user):
    return user.get_full_name().strip() or user.username


def course_completion_eligible(enrollment):
    enrollment = with_progress(
        Enrollment.objects.filter(pk=enrollment.pk).select_related("student", "course")
    ).first()
    return bool(
        enrollment
        and enrollment.student.role == enrollment.student.Role.STUDENT
        and enrollment.status != Enrollment.Status.CANCELLED
        and enrollment.available_lessons_count > 0
        and enrollment.completed_lessons_count >= enrollment.available_lessons_count
        and enrollment.progress_percentage == 100
    )


def examination_achievement_eligible(attempt):
    examination = attempt.examination
    if (
        attempt.status not in SUBMITTED_STATUSES
        or not attempt.submitted_at
        or examination.exam_type == Examination.ExamType.PRACTICE_QUIZ
    ):
        return False
    if examination.passing_marks:
        return attempt.score >= Decimal(examination.passing_marks)
    return attempt.passed and attempt.percentage >= Decimal(examination.passing_percentage)


def issue_course_certificate(enrollment):
    if not course_completion_eligible(enrollment):
        return None

    enrollment = Enrollment.objects.select_related("student", "course").get(pk=enrollment.pk)
    try:
        with transaction.atomic():
            certificate, _ = Certificate.objects.get_or_create(
                student=enrollment.student,
                course=enrollment.course,
                certificate_type=Certificate.Type.COURSE_COMPLETION,
                defaults={
                    "student_name": _full_name(enrollment.student),
                    "achievement_name": enrollment.course.title,
                },
            )
    except IntegrityError:
        certificate = Certificate.objects.get(
            student=enrollment.student,
            course=enrollment.course,
            certificate_type=Certificate.Type.COURSE_COMPLETION,
        )
    ensure_certificate_pdf(certificate)
    return certificate


def issue_exam_certificate(attempt):
    attempt = ExamAttempt.objects.select_related(
        "student",
        "examination",
        "examination__course",
    ).get(pk=attempt.pk)
    if not examination_achievement_eligible(attempt):
        return None

    try:
        with transaction.atomic():
            certificate, _ = Certificate.objects.get_or_create(
                student=attempt.student,
                examination=attempt.examination,
                certificate_type=Certificate.Type.EXAM_ACHIEVEMENT,
                defaults={
                    "course": attempt.examination.course,
                    "attempt": attempt,
                    "student_name": _full_name(attempt.student),
                    "achievement_name": attempt.examination.title,
                    "marks_obtained": attempt.score,
                    "total_marks": attempt.examination.maximum_marks,
                    "percentage": attempt.percentage,
                },
            )
    except IntegrityError:
        certificate = Certificate.objects.get(
            student=attempt.student,
            examination=attempt.examination,
            certificate_type=Certificate.Type.EXAM_ACHIEVEMENT,
        )
    ensure_certificate_pdf(certificate)
    return certificate


def ensure_eligible_certificates(student):
    enrollments = with_progress(
        Enrollment.objects.filter(
            student=student,
        ).exclude(status=Enrollment.Status.CANCELLED).select_related("student", "course")
    )
    for enrollment in enrollments:
        issue_course_certificate(enrollment)

    attempts = ExamAttempt.objects.filter(
        student=student,
        status__in=SUBMITTED_STATUSES,
        passed=True,
    ).select_related("student", "examination", "examination__course")
    for attempt in attempts:
        issue_exam_certificate(attempt)


def _verification_url(certificate):
    path = reverse("certificates:verify", args=(certificate.certificate_id,))
    base_url = getattr(settings, "CERTIFICATE_PUBLIC_BASE_URL", "").strip().rstrip("/")
    parsed_url = urlsplit(base_url)
    if (
        parsed_url.scheme not in {"http", "https"}
        or not parsed_url.netloc
        or not parsed_url.hostname
        or parsed_url.username
        or parsed_url.password
        or parsed_url.query
        or parsed_url.fragment
    ):
        raise ValueError(
            "CERTIFICATE_PUBLIC_BASE_URL must be an absolute HTTP(S) base URL "
            "without credentials, query, or fragment."
        )
    if not settings.DEBUG:
        hostname = (parsed_url.hostname or "").lower()
        try:
            address = ipaddress.ip_address(hostname)
        except ValueError:
            address = None
        if (
            parsed_url.scheme != "https"
            or hostname == "localhost"
            or hostname.endswith(".localhost")
            or hostname.endswith(".local")
            or (address is not None and not address.is_global)
        ):
            raise ValueError(
                "Production certificate URLs must use HTTPS and a public hostname."
            )
    return f"{base_url}{path}"


def _draw_certificate_asset(
    pdf,
    setting_name,
    filename,
    x,
    y,
    max_width,
    max_height,
):
    configured_path = Path(getattr(settings, setting_name))
    asset_path = (
        configured_path
        if configured_path.is_absolute()
        else Path(settings.BASE_DIR) / configured_path
    ).resolve()
    asset_exists = asset_path.is_file()
    logger.info(
        "Certificate asset check: type=%s path=%s exists=%s",
        setting_name,
        asset_path,
        asset_exists,
    )
    if not asset_exists:
        raise ImproperlyConfigured(
            f"Required certificate asset is missing: {asset_path}"
        )

    try:
        image = ImageReader(str(asset_path))
        image_width, image_height = image.getSize()
    except Exception as exc:
        raise ImproperlyConfigured(
            f"Unable to load required certificate asset {asset_path}: {exc}"
        ) from exc
    if image_width <= 0 or image_height <= 0:
        raise ImproperlyConfigured(
            f"Required certificate asset has invalid dimensions: {asset_path}"
        )
    scale = min(max_width / image_width, max_height / image_height)
    width = image_width * scale
    height = image_height * scale
    pdf.drawImage(
        image,
        x + (max_width - width) / 2,
        y + (max_height - height) / 2,
        width=width,
        height=height,
        preserveAspectRatio=True,
        mask="auto",
    )


def _draw_title_ribbon(pdf, center_x, center_y, title, page_width):
    navy = colors.HexColor("#123F43")
    gold = colors.HexColor("#C4A45A")
    ribbon_width = min(520, page_width - 220)
    ribbon_height = 38
    left = center_x - ribbon_width / 2
    right = center_x + ribbon_width / 2
    bottom = center_y - ribbon_height / 2
    top = center_y + ribbon_height / 2

    pdf.saveState()
    pdf.setFillColor(gold)
    for side in (-1, 1):
        tail = pdf.beginPath()
        if side < 0:
            tail.moveTo(left + 18, bottom + 5)
            tail.lineTo(left - 17, bottom - 7)
            tail.lineTo(left - 7, center_y)
            tail.lineTo(left - 17, top + 7)
            tail.lineTo(left + 18, top - 5)
        else:
            tail.moveTo(right - 18, bottom + 5)
            tail.lineTo(right + 17, bottom - 7)
            tail.lineTo(right + 7, center_y)
            tail.lineTo(right + 17, top + 7)
            tail.lineTo(right - 18, top - 5)
        tail.close()
        pdf.drawPath(tail, fill=1, stroke=0)

    pdf.setFillColor(navy)
    pdf.setStrokeColor(gold)
    pdf.setLineWidth(1.4)
    pdf.rect(left, bottom, ribbon_width, ribbon_height, fill=1, stroke=1)
    font_size = 21
    while (
        stringWidth(title, "CertificateSans-Bold", font_size) > ribbon_width - 34
        and font_size > 14
    ):
        font_size -= 1
    pdf.setFillColor(colors.white)
    pdf.setFont("CertificateSans-Bold", font_size)
    pdf.drawCentredString(center_x, center_y - font_size * 0.34, title)
    pdf.restoreState()


def _course_period(certificate):
    enrollment = Enrollment.objects.filter(
        student_id=certificate.student_id,
        course_id=certificate.course_id,
    ).only("enrolled_at", "completed_at").first()
    if not enrollment:
        return None, None
    start_date = (
        timezone.localtime(enrollment.enrolled_at).date()
        if enrollment.enrolled_at
        else None
    )
    end_date = (
        timezone.localtime(enrollment.completed_at).date()
        if enrollment.completed_at
        else None
    )
    return start_date, end_date


def _register_certificate_fonts():
    font_dir = Path(reportlab.__file__).resolve().parent / "fonts"
    fonts = {
        "CertificateSans": "Vera.ttf",
        "CertificateSans-Bold": "VeraBd.ttf",
        "CertificateSans-Italic": "VeraIt.ttf",
        "CertificateSans-BoldItalic": "VeraBI.ttf",
    }
    for font_name, filename in fonts.items():
        if font_name not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont(font_name, str(font_dir / filename)))
    pdfmetrics.registerFontFamily(
        "CertificateSans",
        normal="CertificateSans",
        bold="CertificateSans-Bold",
        italic="CertificateSans-Italic",
        boldItalic="CertificateSans-BoldItalic",
    )

    windows_fonts = Path(os.environ.get("WINDIR", "C:\\Windows")) / "Fonts"
    script_candidates = (
        windows_fonts / "MTCORSVA.TTF",
        windows_fonts / "FRSCRIPT.TTF",
        Path("/usr/share/fonts/truetype/urw-base35/Z003-MediumItalic.ttf"),
    )
    script_font_path = next((path for path in script_candidates if path.is_file()), None)
    if script_font_path:
        if "CertificateScript" not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont("CertificateScript", str(script_font_path)))
        return "CertificateScript"
    return "CertificateSans-Italic"


def _draw_paragraph(pdf, text, style, top, width):
    paragraph = Paragraph(text, style)
    _, height = paragraph.wrap(width, A4[0])
    paragraph.drawOn(pdf, (landscape(A4)[0] - width) / 2, top - height)
    return top - height


def _draw_corner_shapes(pdf, page_width, page_height):
    teal = colors.HexColor("#123F43")
    gold = colors.HexColor("#C4A45A")

    pdf.saveState()
    pdf.setFillColor(teal)
    top_left = pdf.beginPath()
    top_left.moveTo(0, page_height)
    top_left.lineTo(132, page_height)
    top_left.lineTo(0, page_height - 92)
    top_left.close()
    pdf.drawPath(top_left, fill=1, stroke=0)

    bottom_right = pdf.beginPath()
    bottom_right.moveTo(page_width, 0)
    bottom_right.lineTo(page_width, 96)
    bottom_right.lineTo(page_width - 138, 0)
    bottom_right.close()
    pdf.drawPath(bottom_right, fill=1, stroke=0)

    pdf.setStrokeColor(gold)
    pdf.setLineWidth(1)
    for offset in (24, 45):
        pdf.line(0, page_height - 92 + offset, 132 - offset * 1.43, page_height)
        pdf.line(page_width - 138 + offset * 1.44, 0, page_width, 96 - offset * 0.70)
    pdf.restoreState()


def _draw_medal(pdf, center_x, center_y):
    gold = colors.HexColor("#C4A45A")
    deep_gold = colors.HexColor("#A98132")
    teal = colors.HexColor("#123F43")

    pdf.saveState()
    pdf.setStrokeColor(deep_gold)
    pdf.setLineWidth(2)
    for direction in (-1, 1):
        branch = pdf.beginPath()
        branch.moveTo(center_x + direction * 34, center_y - 19)
        branch.curveTo(
            center_x + direction * 59,
            center_y - 3,
            center_x + direction * 59,
            center_y + 29,
            center_x + direction * 37,
            center_y + 43,
        )
        pdf.drawPath(branch, stroke=1, fill=0)
        for index in range(4):
            leaf_x = center_x + direction * (39 + (index % 2) * 11)
            leaf_y = center_y - 9 + index * 12
            pdf.saveState()
            pdf.translate(leaf_x, leaf_y)
            pdf.rotate(direction * (35 if index % 2 == 0 else -35))
            pdf.setFillColor(gold if index % 2 == 0 else deep_gold)
            pdf.ellipse(-3, -7, 3, 7, fill=1, stroke=0)
            pdf.restoreState()

    left_ribbon = pdf.beginPath()
    left_ribbon.moveTo(center_x - 17, center_y - 15)
    left_ribbon.lineTo(center_x - 28, center_y - 57)
    left_ribbon.lineTo(center_x - 8, center_y - 48)
    left_ribbon.lineTo(center_x + 1, center_y - 20)
    left_ribbon.close()
    pdf.setFillColor(deep_gold)
    pdf.drawPath(left_ribbon, fill=1, stroke=0)

    right_ribbon = pdf.beginPath()
    right_ribbon.moveTo(center_x + 17, center_y - 15)
    right_ribbon.lineTo(center_x + 28, center_y - 57)
    right_ribbon.lineTo(center_x + 8, center_y - 48)
    right_ribbon.lineTo(center_x - 1, center_y - 20)
    right_ribbon.close()
    pdf.setFillColor(gold)
    pdf.drawPath(right_ribbon, fill=1, stroke=0)

    points = []
    for index in range(32):
        angle = index * math.pi / 16
        radius = 30 if index % 2 == 0 else 26
        points.append((center_x + radius * math.cos(angle), center_y + radius * math.sin(angle)))
    seal = pdf.beginPath()
    seal.moveTo(*points[0])
    for point in points[1:]:
        seal.lineTo(*point)
    seal.close()
    pdf.setFillColor(gold)
    pdf.drawPath(seal, fill=1, stroke=0)
    pdf.setFillColor(teal)
    pdf.circle(center_x, center_y, 21, fill=1, stroke=0)
    pdf.setStrokeColor(gold)
    pdf.setLineWidth(1)
    pdf.circle(center_x, center_y, 17, fill=0, stroke=1)

    star = pdf.beginPath()
    star_points = []
    for index in range(10):
        angle = (index * 36 - 90) * math.pi / 180
        radius = 10 if index % 2 == 0 else 4.5
        star_points.append((center_x + radius * math.cos(angle), center_y + radius * math.sin(angle)))
    star.moveTo(*star_points[0])
    for point in star_points[1:]:
        star.lineTo(*point)
    star.close()
    pdf.setFillColor(gold)
    pdf.drawPath(star, fill=1, stroke=0)
    pdf.restoreState()


def _authorized_instructor_name(certificate):
    if not certificate.course_id:
        return ""
    instructor = certificate.course.teacher
    if (
        instructor.role != "teacher"
        or instructor.teacher_status != "approved"
        or not instructor.is_active
    ):
        return ""
    return instructor.get_full_name().strip()


def _build_certificate_pdf(certificate):
    verification_url = _verification_url(certificate)
    logger.info(
        "Generating certificate PDF: certificate_id=%s verification_url=%s",
        certificate.certificate_id,
        verification_url,
    )
    buffer = io.BytesIO()
    page_width, page_height = landscape(A4)
    pdf = canvas.Canvas(buffer, pagesize=(page_width, page_height))
    pdf.setTitle(f"{certificate.title} - {certificate.certificate_id}")
    pdf.setAuthor("Nimma Guru")
    script_font = _register_certificate_fonts()
    ivory = colors.HexColor("#FFFEFA")
    teal = colors.HexColor("#123F43")
    gold = colors.HexColor("#C4A45A")

    pdf.setFillColor(ivory)
    pdf.rect(0, 0, page_width, page_height, fill=1, stroke=0)
    _draw_corner_shapes(pdf, page_width, page_height)

    pdf.setStrokeColor(gold)
    pdf.setLineWidth(2)
    pdf.rect(20, 20, page_width - 40, page_height - 40, fill=0, stroke=1)
    pdf.setLineWidth(0.7)
    pdf.rect(27, 27, page_width - 54, page_height - 54, fill=0, stroke=1)

    center_x = page_width / 2
    _draw_certificate_asset(
        pdf,
        "CERTIFICATE_LOGO_PATH",
        "nimma_guru_logo.png",
        38,
        page_height - 128,
        130,
        64,
    )
    pdf.setFillColor(teal)
    pdf.setFont("CertificateSans-Bold", 16)
    pdf.drawCentredString(center_x, page_height - 51, "NIMMA GURU")
    pdf.setFillColor(colors.HexColor("#68766F"))
    pdf.setFont("CertificateSans", 9)
    pdf.drawCentredString(
        center_x,
        page_height - 67,
        "AI-Powered Educational Learning Platform",
    )

    heading = certificate.title.upper()
    _draw_title_ribbon(pdf, center_x, page_height - 111, heading, page_width)

    award_y = page_height - 148
    pdf.setStrokeColor(gold)
    pdf.setLineWidth(0.9)
    pdf.line(center_x - 165, award_y + 3, center_x - 78, award_y + 3)
    pdf.line(center_x + 78, award_y + 3, center_x + 165, award_y + 3)
    for offset in (-70, 70):
        ornament = pdf.beginPath()
        ornament.moveTo(center_x + offset, award_y + 3)
        ornament.lineTo(center_x + offset + 4, award_y + 7)
        ornament.lineTo(center_x + offset + 8, award_y + 3)
        ornament.lineTo(center_x + offset + 4, award_y - 1)
        ornament.close()
        pdf.setFillColor(gold)
        pdf.drawPath(ornament, fill=1, stroke=0)

    pdf.setFillColor(colors.HexColor("#596A68"))
    pdf.setFont("CertificateSans-Bold", 9)
    recipient_label = (
        "THIS CERTIFICATE IS PRESENTED TO"
        if certificate.certificate_type == Certificate.Type.COURSE_COMPLETION
        else "THIS CERTIFICATE IS AWARDED TO"
    )
    pdf.drawCentredString(center_x, award_y - 2, recipient_label)

    name_width = page_width - 190
    name_font_size = 34
    name_top = page_height - 170
    name_paragraph = None
    name_height = 0
    while True:
        name_style = ParagraphStyle(
            "CertificateRecipient",
            fontName=script_font,
            fontSize=name_font_size,
            leading=name_font_size * 1.18,
            textColor=colors.HexColor("#1B3C3A"),
            alignment=1,
            splitLongWords=1,
        )
        name_paragraph = Paragraph(escape(certificate.student_name), name_style)
        _, name_height = name_paragraph.wrap(name_width, page_height)
        if name_height <= 90 or name_font_size <= 9:
            break
        name_font_size -= 1
    name_paragraph.drawOn(pdf, (page_width - name_width) / 2, name_top - name_height)

    if certificate.certificate_type == Certificate.Type.COURSE_COMPLETION:
        course_name = certificate.course.title if certificate.course_id else certificate.achievement_name
        description = (
            "In recognition of his/her efforts and achievements in completing "
            f"Course in <b>{escape(course_name)}</b>."
        )
    else:
        course_name = certificate.course.title if certificate.course_id else ""
        description = (
            "For successfully passing the formal examination "
            f"<b>{escape(certificate.achievement_name)}</b>"
            + (f" in <b>{escape(course_name)}</b>" if course_name else "")
            + " offered through Nimma Guru &ndash; AI-Powered Educational Learning Platform."
        )
    description_top = name_top - name_height - 14
    description_style = ParagraphStyle(
        "CertificateDescription",
        fontName="CertificateSans",
        fontSize=11,
        leading=15,
        textColor=colors.HexColor("#455B58"),
        alignment=1,
        splitLongWords=1,
    )
    description_bottom = _draw_paragraph(
        pdf,
        description,
        description_style,
        description_top,
        page_width - 170,
    )

    if certificate.certificate_type == Certificate.Type.COURSE_COMPLETION:
        start_date, end_date = _course_period(certificate)
        start_text = start_date.strftime("%B %d, %Y") if start_date else "Not recorded"
        end_text = end_date.strftime("%B %d, %Y") if end_date else "Not recorded"
        dates_style = ParagraphStyle(
            "CertificateCourseDates",
            fontName="CertificateSans",
            fontSize=9,
            leading=12,
            textColor=colors.HexColor("#455B58"),
            alignment=1,
        )
        description_bottom = _draw_paragraph(
            pdf,
            f"Conducted From {escape(start_text)} to {escape(end_text)}",
            dates_style,
            description_bottom - 8,
            page_width - 170,
        )

    if certificate.certificate_type == Certificate.Type.EXAM_ACHIEVEMENT:
        def display_mark(value):
            return format(Decimal(value or 0).normalize(), "f")

        score_text = (
            f"Marks obtained: {display_mark(certificate.marks_obtained)} / "
            f"{display_mark(certificate.total_marks)}"
        )
        if certificate.percentage is not None:
            score_text += f"  |  Percentage: {display_mark(certificate.percentage)}%"
        pdf.setFillColor(teal)
        pdf.setFont("CertificateSans-Bold", 9.5)
        pdf.drawCentredString(center_x, description_bottom - 16, score_text)

    _draw_medal(pdf, center_x, 190)

    pdf.setFillColor(colors.HexColor("#52625E"))
    pdf.setFont("CertificateSans", 8)
    pdf.drawString(43, 47, f"Issue date: {certificate.issue_date:%B %d, %Y}")
    pdf.drawString(43, 34, f"Certificate ID: {certificate.certificate_id}")

    signature_y = 91
    pdf.setStrokeColor(colors.HexColor("#8E927F"))
    pdf.setLineWidth(0.7)
    left_signature_x = 200
    right_signature_x = page_width - 223
    pdf.line(left_signature_x - 82, signature_y, left_signature_x + 82, signature_y)
    pdf.line(right_signature_x - 82, signature_y, right_signature_x + 82, signature_y)
    _draw_certificate_asset(
        pdf,
        "CERTIFICATE_SIGNATURE_PATH",
        "authorized_signature.jpg",
        left_signature_x - 68,
        signature_y + 3,
        136,
        35,
    )
    pdf.setFillColor(colors.HexColor("#53645F"))
    pdf.setFont("CertificateSans", 7.5)
    pdf.drawCentredString(left_signature_x, 75, "Authorized Platform Representative")
    pdf.drawCentredString(right_signature_x, 75, "Course Instructor")
    instructor_name = _authorized_instructor_name(certificate)
    if instructor_name:
        pdf.setFillColor(teal)
        pdf.setFont("CertificateSans", 8)
        pdf.drawCentredString(right_signature_x, 99, instructor_name)

    qr = qrcode.QRCode(box_size=6, border=2)
    qr.add_data(verification_url)
    qr.make(fit=True)
    qr_image = qr.make_image(fill_color="#123F43", back_color="white")
    qr_buffer = io.BytesIO()
    qr_image.save(qr_buffer, format="PNG")
    qr_buffer.seek(0)
    qr_x = page_width - 104
    qr_y = 111
    pdf.setFillColor(colors.white)
    pdf.setStrokeColor(gold)
    pdf.setLineWidth(0.6)
    pdf.rect(qr_x - 3, qr_y - 3, 58, 58, fill=1, stroke=1)
    pdf.drawImage(
        ImageReader(qr_buffer),
        qr_x,
        qr_y,
        width=52,
        height=52,
        preserveAspectRatio=True,
    )
    pdf.setFillColor(colors.HexColor("#1F7A4D"))
    pdf.circle(qr_x + 26, 181, 3, fill=1, stroke=0)
    pdf.setFillColor(colors.HexColor("#53645F"))
    pdf.setFont("CertificateSans-Bold", 7)
    pdf.drawCentredString(qr_x + 26, 176, "QR Verification")
    pdf.setFont("CertificateSans", 6.5)
    pdf.drawCentredString(qr_x + 26, 101, "Scan to verify certificate")
    pdf.showPage()
    pdf.save()
    buffer.seek(0)
    return buffer.read()


def ensure_certificate_pdf(certificate):
    try:
        current_design_filename = (
            f"{certificate.certificate_id}-{CERTIFICATE_PDF_DESIGN_VERSION}.pdf"
        )
        if (
            certificate.pdf
            and certificate.pdf.name.endswith(current_design_filename)
            and certificate.pdf.storage.exists(certificate.pdf.name)
        ):
            return True
        content = _build_certificate_pdf(certificate)
        certificate.pdf.save(
            current_design_filename,
            ContentFile(content),
            save=False,
        )
        certificate.generation_error = ""
        certificate.save(update_fields=("pdf", "generation_error"))
        try:
            pdf_path = certificate.pdf.path
        except (NotImplementedError, AttributeError):
            pdf_path = certificate.pdf.name
        logger.info(
            "Generated certificate PDF: certificate_id=%s pdf_path=%s",
            certificate.certificate_id,
            pdf_path,
        )
        return True
    except Exception as exc:
        logger.exception(
            "Certificate PDF generation failed: certificate_id=%s",
            certificate.certificate_id,
        )
        certificate.generation_error = str(exc)[:2000]
        certificate.save(update_fields=("generation_error",))
        return False


def teacher_certificate_data(teacher):
    courses = teacher.created_courses.all()
    issued = Certificate.objects.filter(course__teacher=teacher).select_related(
        "student", "course", "examination"
    )
    eligible_students = []
    enrollments = list(with_progress(
        Enrollment.objects.filter(
            course__teacher=teacher,
        ).exclude(status=Enrollment.Status.CANCELLED).select_related("student", "course")
    ))
    for enrollment in enrollments:
        if (
            enrollment.available_lessons_count > 0
            and enrollment.completed_lessons_count >= enrollment.available_lessons_count
            and enrollment.progress_percentage == 100
            and not Certificate.objects.filter(
                student=enrollment.student,
                course=enrollment.course,
                certificate_type=Certificate.Type.COURSE_COMPLETION,
            ).exists()
        ):
            eligible_students.append(enrollment)
    eligible_examinations = []
    candidate_attempts = ExamAttempt.objects.filter(
        examination__teacher=teacher,
        status__in=SUBMITTED_STATUSES,
        passed=True,
    ).select_related("student", "examination", "examination__course")
    seen_achievements = set()
    for attempt in candidate_attempts:
        achievement_key = (attempt.student_id, attempt.examination_id)
        if achievement_key in seen_achievements:
            continue
        if examination_achievement_eligible(attempt) and not Certificate.objects.filter(
            student=attempt.student,
            examination=attempt.examination,
            certificate_type=Certificate.Type.EXAM_ACHIEVEMENT,
        ).exists():
            eligible_examinations.append(attempt)
            seen_achievements.add(achievement_key)
    return {
        "courses": courses,
        "issued_certificates": issued.order_by("-issue_date", "-pk"),
        "eligible_students": eligible_students,
        "eligible_examinations": eligible_examinations,
        "course_progress": enrollments,
    }


def certificate_summary_queryset():
    return Certificate.objects.select_related(
        "student", "course", "examination", "attempt", "revoked_by"
    )
