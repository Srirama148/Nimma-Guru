import tempfile
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

import pymupdf
import qrcode
from PIL import Image
from django.conf import settings
from django.core.files.base import ContentFile
from django.core.exceptions import ImproperlyConfigured
from django.test import TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from courses.models import Course, CourseCategory, Enrollment, LessonProgress, Subject
from examinations.models import ExamAnswer, ExamAttempt, ExamQuestion, Examination
from materials.models import StudyMaterial

from .models import Certificate
from .services import (
    _build_certificate_pdf,
    _verification_url,
    ensure_eligible_certificates,
    ensure_certificate_pdf,
    issue_course_certificate,
    issue_exam_certificate,
)


@override_settings(CERTIFICATE_PUBLIC_BASE_URL="https://certificates.nimmaguru.test")
class CertificateWorkflowTests(TransactionTestCase):
    def setUp(self):
        self.private_media = tempfile.TemporaryDirectory()
        self.addCleanup(self.private_media.cleanup)
        self.asset_root = tempfile.TemporaryDirectory()
        self.addCleanup(self.asset_root.cleanup)
        asset_directory = Path(self.asset_root.name) / "static" / "certificates"
        asset_directory.mkdir(parents=True)
        Image.new("RGB", (240, 120), "#123F43").save(
            asset_directory / "nimma_guru_logo.png",
        )
        Image.new("RGB", (240, 80), "white").save(
            asset_directory / "authorized_signature.jpg",
        )
        self.settings_override = override_settings(
            PRIVATE_MEDIA_ROOT=self.private_media.name,
            BASE_DIR=Path(self.asset_root.name),
            CERTIFICATE_LOGO_PATH=asset_directory / "nimma_guru_logo.png",
            CERTIFICATE_SIGNATURE_PATH=asset_directory / "authorized_signature.jpg",
        )
        self.settings_override.enable()
        self.addCleanup(self.settings_override.disable)

        self.teacher = User.objects.create_user(
            username="certificate_teacher",
            email="certificate-teacher@example.test",
            password="TestPassword123!",
            first_name="Course",
            last_name="Teacher",
            role=User.Role.TEACHER,
            teacher_status=User.TeacherStatus.APPROVED,
        )
        self.student = User.objects.create_user(
            username="certificate_student",
            email="private-student@example.test",
            password="TestPassword123!",
            first_name="Riya",
            last_name="Student",
            role=User.Role.STUDENT,
        )
        self.other_student = User.objects.create_user(
            username="certificate_other",
            email="other-private@example.test",
            password="TestPassword123!",
            first_name="Other",
            last_name="Learner",
            role=User.Role.STUDENT,
        )
        self.admin = User.objects.create_superuser(
            username="certificate_admin",
            email="certificate-admin@example.test",
            password="TestPassword123!",
        )
        self.category = CourseCategory.objects.create(name="Certificates")
        self.subject = Subject.objects.create(
            name="Certificate Subject",
            subject_code="CERT101",
            department="CSE",
            semester=1,
        )
        self.course = Course.objects.create(
            title="Python Foundations",
            description="Course description",
            category=self.category,
            subject=self.subject,
            teacher=self.teacher,
            difficulty_level=Course.DifficultyLevel.BEGINNER,
            duration="4 weeks",
            status=Course.Status.PUBLISHED,
        )
        self.enrollment = Enrollment.objects.create(student=self.student, course=self.course)
        self.lessons = [
            StudyMaterial.objects.create(
                title=f"Lesson {number}",
                description="Published lesson",
                course=self.course,
                subject=self.subject,
                semester=self.subject.semester,
                uploaded_by=self.teacher,
                material_type=StudyMaterial.MaterialType.VIDEO,
                video_url="https://www.youtube.com/watch?v=abcdefghijk",
                status=StudyMaterial.Status.PUBLISHED,
                order=number,
            )
            for number in (1, 2)
        ]

    def _create_exam(self, *, exam_type=Examination.ExamType.CLASS_TEST, passing_percentage=50):
        return Examination.objects.create(
            title="Python Assessment",
            description="Formal assessment",
            teacher=self.teacher,
            course=self.course,
            subject=self.subject,
            duration_minutes=20,
            total_marks=2,
            passing_marks=1,
            passing_percentage=passing_percentage,
            status=Examination.Status.PUBLISHED,
            exam_type=exam_type,
        )

    def _create_attempt(self, exam, *, answer="A"):
        question = ExamQuestion.objects.create(
            examination=exam,
            question_text="Which language is used here?",
            option_a="Python",
            option_b="Ruby",
            correct_answer="A",
            marks=2,
            order=1,
        )
        attempt = ExamAttempt.objects.create(
            examination=exam,
            student=self.student,
            started_at=timezone.now() - timedelta(minutes=1),
            status=ExamAttempt.Status.IN_PROGRESS,
        )
        ExamAnswer.objects.create(
            attempt=attempt,
            question=question,
            selected_answer=answer,
        )
        return attempt

    def test_incomplete_course_does_not_issue_certificate(self):
        first_progress = LessonProgress.objects.create(enrollment=self.enrollment, lesson=self.lessons[0])
        first_progress.is_completed = True
        first_progress.save(update_fields=("is_completed", "completed_at", "updated_at"))
        self.assertEqual(self.enrollment.__class__.objects.get(pk=self.enrollment.pk).status, Enrollment.Status.ACTIVE)
        self.assertFalse(Certificate.objects.filter(student=self.student, course=self.course).exists())
        self.assertIsNone(issue_course_certificate(self.enrollment))

    def test_completion_automatically_issues_one_pdf_certificate(self):
        for lesson in self.lessons:
            progress = LessonProgress.objects.create(enrollment=self.enrollment, lesson=lesson)
            progress.is_completed = True
            progress.save(update_fields=("is_completed", "completed_at", "updated_at"))

        certificate = Certificate.objects.get(
            student=self.student,
            course=self.course,
            certificate_type=Certificate.Type.COURSE_COMPLETION,
        )
        self.assertEqual(certificate.student_name, "Riya Student")
        self.assertTrue(certificate.certificate_id.startswith("CERT-NG-"))
        self.assertTrue(certificate.pdf.name.endswith(".pdf"))
        with certificate.pdf.storage.open(certificate.pdf.name, "rb") as pdf:
            self.assertTrue(pdf.read().startswith(b"%PDF"))
        ensure_eligible_certificates(self.student)
        self.assertEqual(
            Certificate.objects.filter(student=self.student, course=self.course).count(),
            1,
        )

    def test_passing_submitted_formal_exam_issues_certificate(self):
        exam = self._create_exam()
        attempt = self._create_attempt(exam)
        self.client.force_login(self.student)
        response = self.client.post(reverse("examinations:submit_exam", args=(attempt.pk,)))
        self.assertEqual(response.status_code, 302)
        attempt.refresh_from_db()
        certificate = Certificate.objects.get(
            student=self.student,
            examination=exam,
            certificate_type=Certificate.Type.EXAM_ACHIEVEMENT,
        )
        issue_exam_certificate(attempt)
        self.assertTrue(attempt.passed)
        self.assertEqual(certificate.marks_obtained, attempt.score)
        self.assertEqual(certificate.total_marks, exam.maximum_marks)
        self.assertEqual(Certificate.objects.filter(student=self.student, examination=exam).count(), 1)

    def test_passing_marks_are_used_when_configured(self):
        exam = self._create_exam(passing_percentage=75)
        exam.total_marks = 4
        exam.passing_marks = 2
        exam.save(update_fields=("total_marks", "passing_marks"))
        attempt = self._create_attempt(exam)
        ExamQuestion.objects.create(
            examination=exam,
            question_text="A second unanswered question",
            correct_answer="A",
            marks=2,
            order=2,
        )
        self.client.force_login(self.student)
        response = self.client.post(reverse("examinations:submit_exam", args=(attempt.pk,)))
        self.assertEqual(response.status_code, 302)
        attempt.refresh_from_db()
        self.assertEqual(attempt.percentage, 50)
        self.assertTrue(attempt.passed)
        self.assertTrue(Certificate.objects.filter(student=self.student, examination=exam).exists())

    def test_failed_or_practice_exam_does_not_issue_achievement_certificate(self):
        failed_exam = self._create_exam(passing_percentage=100)
        failed_attempt = self._create_attempt(failed_exam, answer="B")
        self.client.force_login(self.student)
        self.client.post(reverse("examinations:submit_exam", args=(failed_attempt.pk,)))
        self.assertFalse(Certificate.objects.filter(examination=failed_exam).exists())

        practice_exam = self._create_exam(exam_type=Examination.ExamType.PRACTICE_QUIZ)
        practice_attempt = self._create_attempt(practice_exam)
        self.client.post(reverse("examinations:submit_exam", args=(practice_attempt.pk,)))
        self.assertFalse(Certificate.objects.filter(examination=practice_exam).exists())

    def test_pdf_failure_does_not_block_submission_and_retry_is_idempotent(self):
        exam = self._create_exam()
        attempt = self._create_attempt(exam)
        self.client.force_login(self.student)
        with self.assertLogs("certificates.services", level="ERROR"):
            with patch("certificates.services._build_certificate_pdf", side_effect=OSError("storage unavailable")):
                response = self.client.post(reverse("examinations:submit_exam", args=(attempt.pk,)))
        self.assertEqual(response.status_code, 302)
        attempt.refresh_from_db()
        self.assertEqual(attempt.status, ExamAttempt.Status.SUBMITTED)
        certificate = Certificate.objects.get(examination=exam, student=self.student)
        self.assertIn("storage unavailable", certificate.generation_error)

        retry_response = self.client.get(reverse("certificates:student_list"))
        self.assertEqual(retry_response.status_code, 200)
        certificate.refresh_from_db()
        self.assertTrue(certificate.pdf.name)
        self.assertEqual(Certificate.objects.filter(examination=exam, student=self.student).count(), 1)

    def test_student_certificate_list_is_private_and_filterable(self):
        own = Certificate.objects.create(
            student=self.student,
            course=self.course,
            certificate_type=Certificate.Type.COURSE_COMPLETION,
            student_name="Riya Student",
            achievement_name=self.course.title,
        )
        other_course = Course.objects.create(
            title="Private course",
            description="Other",
            category=self.category,
            subject=self.subject,
            teacher=self.teacher,
            difficulty_level=Course.DifficultyLevel.BEGINNER,
            duration="1 week",
            status=Course.Status.PUBLISHED,
        )
        Certificate.objects.create(
            student=self.other_student,
            course=other_course,
            certificate_type=Certificate.Type.COURSE_COMPLETION,
            student_name="Other Learner",
            achievement_name=other_course.title,
        )
        self.client.force_login(self.student)
        response = self.client.get(reverse("certificates:student_list"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, own.certificate_id)
        self.assertNotContains(response, "Other Learner")
        self.assertEqual(
            self.client.get(reverse("certificates:detail", args=(own.certificate_id,))).status_code,
            200,
        )
        self.assertEqual(
            self.client.get(reverse("certificates:detail", args=(Certificate.objects.exclude(student=self.student).get().certificate_id,))).status_code,
            404,
        )

    def test_student_dashboard_certificates_shortcut_uses_named_list_route(self):
        self.client.force_login(self.student)
        response = self.client.get(reverse("student_dashboard"))
        self.assertEqual(response.status_code, 200)
        dashboard_html = response.content.decode()
        self.assertIn(f'href="{reverse("certificates:student_list")}"', dashboard_html)
        self.assertIn(f'href="{reverse("courses")}"', dashboard_html)
        self.assertIn("Browse Courses", dashboard_html)
        self.assertIn("Certificates", dashboard_html)
        self.assertIn("View and download your certificates", dashboard_html)
        self.assertNotIn(
            '<span class="dashboard-shortcut shortcut-disabled"><i class="bi bi-patch-check"></i><span>Certificates</span>',
            dashboard_html,
        )

    def test_student_certificate_list_has_exact_empty_state(self):
        self.client.force_login(self.student)
        response = self.client.get(reverse("certificates:student_list"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            "No certificates available yet. Complete your courses or pass an eligible examination to earn certificates.",
        )

    def test_student_certificate_list_groups_course_and_exam_certificates(self):
        course_certificate = Certificate.objects.create(
            student=self.student,
            course=self.course,
            certificate_type=Certificate.Type.COURSE_COMPLETION,
            student_name="Riya Student",
            achievement_name=self.course.title,
        )
        exam = self._create_exam()
        attempt = self._create_attempt(exam)
        exam_certificate = Certificate.objects.create(
            student=self.student,
            course=self.course,
            examination=exam,
            attempt=attempt,
            certificate_type=Certificate.Type.EXAM_ACHIEVEMENT,
            student_name="Riya Student",
            achievement_name=exam.title,
        )
        self.client.force_login(self.student)
        response = self.client.get(reverse("certificates:student_list"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Course Completion Certificates")
        self.assertContains(response, "Examination Achievement Certificates")
        self.assertContains(response, course_certificate.certificate_id)
        self.assertContains(response, exam_certificate.certificate_id)
        self.assertContains(response, "View Certificate")
        self.assertContains(response, "Download PDF")

    def test_teacher_scope_admin_revocation_and_public_verification_privacy(self):
        certificate = Certificate.objects.create(
            student=self.student,
            course=self.course,
            certificate_type=Certificate.Type.COURSE_COMPLETION,
            student_name="Riya Student",
            achievement_name=self.course.title,
        )
        self.client.force_login(self.teacher)
        self.assertEqual(self.client.get(reverse("certificates:teacher_manage")).status_code, 200)
        other_teacher = User.objects.create_user(
            username="certificate_other_teacher",
            email="certificate-other-teacher@example.test",
            password="TestPassword123!",
            role=User.Role.TEACHER,
            teacher_status=User.TeacherStatus.APPROVED,
        )
        other_course = Course.objects.create(
            title="Another teacher course",
            description="Other",
            category=self.category,
            subject=self.subject,
            teacher=other_teacher,
            difficulty_level=Course.DifficultyLevel.BEGINNER,
            duration="2 weeks",
            status=Course.Status.PUBLISHED,
        )
        private_certificate = Certificate.objects.create(
            student=self.student,
            course=other_course,
            certificate_type=Certificate.Type.COURSE_COMPLETION,
            student_name="Riya Student",
            achievement_name=other_course.title,
        )
        self.assertEqual(
            self.client.get(reverse("certificates:pdf", args=(private_certificate.certificate_id,))).status_code,
            403,
        )
        self.client.force_login(self.other_student)
        self.assertEqual(self.client.get(reverse("certificates:teacher_manage")).status_code, 403)

        self.client.force_login(self.admin)
        admin_url = reverse("certificates:admin_manage")
        self.assertEqual(self.client.get(admin_url).status_code, 200)
        self.assertEqual(
            self.client.post(reverse("certificates:revoke", args=(certificate.certificate_id,)), {"reason": ""}).status_code,
            302,
        )
        certificate.refresh_from_db()
        self.assertEqual(certificate.status, Certificate.Status.ACTIVE)
        self.client.post(
            reverse("certificates:revoke", args=(certificate.certificate_id,)),
            {"reason": "Issued in error"},
        )
        certificate.refresh_from_db()
        self.assertEqual(certificate.status, Certificate.Status.REVOKED)
        self.assertEqual(certificate.revocation_reason, "Issued in error")

        self.client.logout()
        verification = self.client.get(reverse("certificates:verify", args=(certificate.certificate_id,)))
        self.assertEqual(verification.status_code, 200)
        self.assertContains(verification, "Certificate Revoked")
        self.assertContains(verification, "Riya S.")
        self.assertNotContains(verification, self.student.email)
        self.assertNotContains(verification, "marks_obtained")
        self.assertContains(
            self.client.get(reverse("certificates:verify", args=("CERT-NG-INVALID",))),
            "Certificate Not Found",
        )

    def test_certificate_pdf_endpoint_requires_ownership_and_returns_pdf(self):
        certificate = Certificate.objects.create(
            student=self.student,
            course=self.course,
            certificate_type=Certificate.Type.COURSE_COMPLETION,
            student_name="Riya Student",
            achievement_name=self.course.title,
        )
        self.client.force_login(self.student)
        response = self.client.get(reverse("certificates:pdf", args=(certificate.certificate_id,)))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertIn("inline", response.get("Content-Disposition", ""))
        self.assertTrue(b"".join(response.streaming_content).startswith(b"%PDF"))
        response.close()
        download_response = self.client.get(
            reverse("certificates:pdf", args=(certificate.certificate_id,)),
            {"download": "1"},
        )
        self.assertEqual(download_response.status_code, 200)
        self.assertIn("attachment", download_response.get("Content-Disposition", ""))
        self.assertTrue(b"".join(download_response.streaming_content).startswith(b"%PDF"))
        download_response.close()

    def test_pdf_contains_exam_and_course_details_and_qr_verification_url(self):
        exam = self._create_exam()
        attempt = self._create_attempt(exam)
        certificate = Certificate.objects.create(
            student=self.student,
            course=self.course,
            examination=exam,
            attempt=attempt,
            certificate_type=Certificate.Type.EXAM_ACHIEVEMENT,
            student_name="Riya Student",
            achievement_name=exam.title,
            marks_obtained=2,
            total_marks=2,
            percentage=100,
        )
        qr_urls = []
        original_add_data = qrcode.QRCode.add_data

        def capture_qr_url(qr, data, *args, **kwargs):
            qr_urls.append(data)
            return original_add_data(qr, data, *args, **kwargs)

        with patch("certificates.services.qrcode.QRCode.add_data", new=capture_qr_url):
            pdf_data = _build_certificate_pdf(certificate)
        with pymupdf.open(stream=pdf_data, filetype="pdf") as document:
            page_text = document[0].get_text()
            page = document[0]
            self.assertEqual(len(document), 1)
            self.assertGreater(page.rect.width, page.rect.height)
        self.assertIn("Python Assessment", page_text)
        self.assertIn("Python Foundations", page_text)
        self.assertIn("Riya Student", page_text)
        self.assertIn("CERTIFICATE OF ACHIEVEMENT", page_text)
        self.assertIn(certificate.certificate_id, page_text)
        self.assertIn(certificate.issue_date.strftime("%B %d, %Y"), page_text)
        self.assertIn("2 / 2", page_text)
        self.assertIn("100%", page_text)
        self.assertEqual(
            qr_urls,
            [
                f"{settings.CERTIFICATE_PUBLIC_BASE_URL.rstrip('/')}"
                f"{reverse('certificates:verify', args=(certificate.certificate_id,))}"
            ],
        )

    def test_verification_url_is_valid_and_production_requires_public_https(self):
        certificate = Certificate.objects.create(
            student=self.student,
            course=self.course,
            certificate_type=Certificate.Type.COURSE_COMPLETION,
            student_name="Riya Student",
            achievement_name=self.course.title,
        )
        verification_path = reverse("certificates:verify", args=(certificate.certificate_id,))
        with override_settings(
            DEBUG=False,
            CERTIFICATE_PUBLIC_BASE_URL="https://certificates.nimmaguru.test/",
        ):
            self.assertEqual(
                _verification_url(certificate),
                f"https://certificates.nimmaguru.test{verification_path}",
            )
        for invalid_base_url in (
            "http://certificates.nimmaguru.test",
            "https://localhost:8000",
            "https://127.0.0.1",
            "file:///tmp/certificate",
            "",
        ):
            with self.subTest(base_url=invalid_base_url), override_settings(
                DEBUG=False,
                CERTIFICATE_PUBLIC_BASE_URL=invalid_base_url,
            ):
                with self.assertRaises(ValueError):
                    _verification_url(certificate)

    def test_pdf_generation_fails_clearly_when_required_asset_is_missing(self):
        certificate = Certificate.objects.create(
            student=self.student,
            course=self.course,
            certificate_type=Certificate.Type.COURSE_COMPLETION,
            student_name="Riya Student",
            achievement_name=self.course.title,
        )
        with tempfile.TemporaryDirectory() as empty_asset_root:
            missing_logo = Path(empty_asset_root) / "missing-logo.png"
            with override_settings(CERTIFICATE_LOGO_PATH=missing_logo):
                with self.assertRaisesRegex(
                    ImproperlyConfigured,
                    "missing-logo.png",
                ):
                    _build_certificate_pdf(certificate)

    def test_course_certificate_uses_dynamic_details_and_long_names_do_not_overlap(self):
        long_name = "Riya " + "Ananya " * 12 + "Student"
        long_course_name = "Advanced " + "Applied Machine Learning " * 5
        self.course.title = long_course_name
        self.course.save()
        Enrollment.objects.filter(pk=self.enrollment.pk).update(
            enrolled_at=timezone.now() - timedelta(days=30),
            completed_at=timezone.now() - timedelta(days=2),
        )
        self.enrollment.refresh_from_db()
        certificate = Certificate.objects.create(
            student=self.student,
            course=self.course,
            certificate_type=Certificate.Type.COURSE_COMPLETION,
            student_name=long_name,
            achievement_name=self.course.title,
        )

        with pymupdf.open(
            stream=_build_certificate_pdf(certificate),
            filetype="pdf",
        ) as document:
            page = document[0]
            page_text = " ".join(page.get_text().split())
            text_blocks = page.get_text("blocks")
            page_count = len(document)
            page_width = page.rect.width
            page_height = page.rect.height
            image_count = len(page.get_images())

        self.assertEqual(page_count, 1)
        self.assertGreater(page_width, page_height)
        self.assertGreaterEqual(image_count, 3)
        self.assertIn("CERTIFICATE OF COMPLETION", page_text)
        self.assertIn(long_name, page_text)
        self.assertIn(" ".join(long_course_name.split()), page_text)
        self.assertIn("NIMMA GURU", page_text)
        self.assertIn(
            "Conducted From "
            f"{timezone.localtime(self.enrollment.enrolled_at).strftime('%B %d, %Y')}",
            page_text,
        )
        self.assertIn(
            f"to {timezone.localtime(self.enrollment.completed_at).strftime('%B %d, %Y')}",
            page_text,
        )
        self.assertIn(certificate.issue_date.strftime("%B %d, %Y"), page_text)
        self.assertIn(certificate.certificate_id, page_text)

        name_block = next(block for block in text_blocks if long_name.split()[0] in block[4])
        description_block = next(
            block for block in text_blocks if long_course_name.split()[0] in block[4]
        )
        self.assertLessEqual(name_block[3], description_block[1])

    def test_existing_certificate_pdf_is_refreshed_without_duplicating_record(self):
        certificate = Certificate.objects.create(
            student=self.student,
            course=self.course,
            certificate_type=Certificate.Type.COURSE_COMPLETION,
            student_name="Riya Student",
            achievement_name=self.course.title,
        )
        certificate.pdf.save(
            f"{certificate.certificate_id}.pdf",
            ContentFile(b"%PDF-legacy-certificate"),
            save=True,
        )
        old_pdf_name = certificate.pdf.name
        certificate_count = Certificate.objects.filter(
            student=self.student,
            course=self.course,
            certificate_type=Certificate.Type.COURSE_COMPLETION,
        ).count()

        self.assertTrue(ensure_certificate_pdf(certificate))
        certificate.refresh_from_db()

        self.assertNotEqual(certificate.pdf.name, old_pdf_name)
        self.assertTrue(certificate.pdf.name.endswith("-luxury-v4.pdf"))
        self.assertTrue(certificate.pdf.storage.exists(old_pdf_name))
        self.assertEqual(
            Certificate.objects.filter(
                student=self.student,
                course=self.course,
                certificate_type=Certificate.Type.COURSE_COMPLETION,
            ).count(),
            certificate_count,
        )
        with certificate.pdf.storage.open(certificate.pdf.name, "rb") as pdf_file:
            self.assertTrue(pdf_file.read().startswith(b"%PDF"))

    def test_z_another_student_cannot_download_certificate(self):
        certificate = Certificate.objects.create(
            student=self.student,
            course=self.course,
            certificate_type=Certificate.Type.COURSE_COMPLETION,
            student_name="Riya Student",
            achievement_name=self.course.title,
        )
        self.client.force_login(self.other_student)
        response = self.client.get(reverse("certificates:pdf", args=(certificate.certificate_id,)))
        self.assertEqual(response.status_code, 403)
