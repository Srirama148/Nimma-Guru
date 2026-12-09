import logging

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.decorators import role_required
from accounts.models import User
from courses.models import Course, Enrollment
from courses.progress import with_progress
from examinations.models import ExamAttempt

from .models import Certificate
from .services import (
    certificate_summary_queryset,
    ensure_certificate_pdf,
    ensure_eligible_certificates,
    teacher_certificate_data,
)

logger = logging.getLogger(__name__)


@role_required(User.Role.STUDENT)
def student_certificates(request):
    ensure_eligible_certificates(request.user)
    certificates = Certificate.objects.filter(student=request.user)
    selected_type = request.GET.get("type", "")
    if selected_type in Certificate.Type.values:
        certificates = certificates.filter(certificate_type=selected_type)
    certificates = certificates.order_by("-issue_date", "-pk")
    return render(request, "certificates/student_certificates.html", {
        "course_certificates": certificates.filter(
            certificate_type=Certificate.Type.COURSE_COMPLETION,
        ),
        "exam_certificates": certificates.filter(
            certificate_type=Certificate.Type.EXAM_ACHIEVEMENT,
        ),
        "has_certificates": certificates.exists(),
        "selected_type": selected_type,
        "certificate_types": Certificate.Type.choices,
        "pending_courses": with_progress(
            Enrollment.objects.filter(student=request.user).exclude(
                status=Enrollment.Status.CANCELLED,
            ).select_related("course")
        ).order_by("course__title"),
        "failed_examination_count": ExamAttempt.objects.filter(
            student=request.user,
            status__in=(ExamAttempt.Status.SUBMITTED, ExamAttempt.Status.AUTO_SUBMITTED),
            passed=False,
        ).count(),
        "dashboard_role": "student",
        "dashboard_title": "My Certificates",
    })


@role_required(User.Role.TEACHER)
def teacher_certificates(request):
    data = teacher_certificate_data(request.user)
    data.update(
        dashboard_role="teacher",
        dashboard_title="Certificate Management",
    )
    return render(request, "certificates/teacher_certificates.html", data)


@role_required(User.Role.ADMIN)
def admin_certificates(request):
    certificates = certificate_summary_queryset()
    search = request.GET.get("q", "").strip()
    course_id = request.GET.get("course", "").strip()
    certificate_type = request.GET.get("type", "").strip()
    status = request.GET.get("status", "").strip()
    if search:
        certificates = certificates.filter(
            Q(certificate_id__icontains=search)
            | Q(student_name__icontains=search)
            | Q(student__first_name__icontains=search)
            | Q(student__last_name__icontains=search)
        )
    if course_id.isdigit():
        certificates = certificates.filter(course_id=int(course_id))
    if certificate_type in Certificate.Type.values:
        certificates = certificates.filter(certificate_type=certificate_type)
    if status in Certificate.Status.values:
        certificates = certificates.filter(status=status)
    context = {
        "certificates": certificates.order_by("-issue_date", "-pk"),
        "courses": Course.objects.order_by("title"),
        "search": search,
        "course_filter": course_id,
        "type_filter": certificate_type,
        "status_filter": status,
        "certificate_types": Certificate.Type.choices,
        "certificate_statuses": Certificate.Status.choices,
        "stats": [
            {"label": "Total Issued", "value": Certificate.objects.count(), "icon": "bi-award"},
            {"label": "Total Revoked", "value": Certificate.objects.filter(status=Certificate.Status.REVOKED).count(), "icon": "bi-award-fill"},
        ],
        "dashboard_role": "admin",
        "dashboard_title": "Certificate Management",
    }
    return render(request, "certificates/admin_certificates.html", context)

def _check_certificate_access(user, certificate):
    if user.role == User.Role.STUDENT and certificate.student_id == user.pk:
        return
    if (
        user.role == User.Role.TEACHER
        and user.teacher_status == User.TeacherStatus.APPROVED
        and certificate.course_id
        and certificate.course.teacher_id == user.pk
    ):
        return
    if user.is_staff and (user.is_superuser or user.has_perm("accounts.view_user")):
        return
    raise PermissionDenied


@role_required(User.Role.STUDENT)
def certificate_detail(request, certificate_id):
    certificate = get_object_or_404(
        Certificate.objects.select_related("course", "examination"),
        certificate_id=certificate_id,
        student=request.user,
    )
    return render(request, "certificates/certificate_detail.html", {
        "certificate": certificate,
        "dashboard_role": "student",
        "dashboard_title": certificate.title,
    })


def certificate_pdf(request, certificate_id):
    if not request.user.is_authenticated:
        raise PermissionDenied
    certificate = get_object_or_404(certificate_summary_queryset(), certificate_id=certificate_id)
    _check_certificate_access(request.user, certificate)
    if not ensure_certificate_pdf(certificate):
        raise Http404("The certificate PDF is temporarily unavailable.")
    certificate.pdf.open("rb")
    filename = f"{certificate.certificate_id}.pdf"
    return FileResponse(
        certificate.pdf,
        as_attachment=request.GET.get("download") == "1",
        filename=filename,
        content_type="application/pdf",
    )


def verify_certificate(request, certificate_id):
    certificate = Certificate.objects.filter(certificate_id=certificate_id).first()
    logger.info(
        "Public certificate verification lookup: certificate_id=%s found=%s status=%s",
        certificate_id,
        certificate is not None,
        certificate.status if certificate else "not_found",
    )
    return render(request, "certificates/verify.html", {
        "certificate": certificate,
        "verified_student_name": _public_student_name(certificate.student_name) if certificate else "",
        "verified_course_name": certificate.course.title if certificate and certificate.course_id else "",
    })


def _public_student_name(full_name):
    name_parts = full_name.split()
    if len(name_parts) <= 1:
        return name_parts[0] if name_parts else ""
    return f"{name_parts[0]} {name_parts[-1][0]}."


@role_required(User.Role.ADMIN)
@require_POST
def revoke_certificate(request, certificate_id):
    certificate = get_object_or_404(Certificate, certificate_id=certificate_id)
    reason = request.POST.get("reason", "").strip()
    if not reason:
        messages.error(request, "A revocation reason is required.")
        return redirect("certificates:admin_manage")
    if certificate.status != Certificate.Status.REVOKED:
        certificate.status = Certificate.Status.REVOKED
        certificate.revocation_reason = reason
        certificate.revoked_by = request.user
        certificate.revoked_at = timezone.now()
        certificate.save(update_fields=("status", "revocation_reason", "revoked_by", "revoked_at"))
        messages.success(request, "Certificate revoked. Its original record has been retained.")
    return redirect("certificates:admin_manage")
