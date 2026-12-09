import re
from datetime import timedelta
from io import BytesIO
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.tokens import default_token_generator
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core import mail
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
from PIL import Image

from .models import validate_profile_image_size


User = get_user_model()
STRONG_PASSWORD = "7x!mP2#qL9@vR"


def student_registration_data(**overrides):
	data = {
		"first_name": "Asha",
		"last_name": "Kumar",
		"username": "asha_student",
		"email": "asha@example.test",
		"phone_number": "+91 98765 43210",
		"semester": "4",
		"department": "Computer Science",
		"password1": STRONG_PASSWORD,
		"password2": STRONG_PASSWORD,
	}
	data.update(overrides)
	return data


def teacher_registration_data(**overrides):
	data = {
		"first_name": "Tejas",
		"last_name": "Rao",
		"username": "tejas_teacher",
		"email": "tejas@example.test",
		"department": "Computer Science",
		"qualification": "M.Tech",
		"password1": STRONG_PASSWORD,
		"password2": STRONG_PASSWORD,
	}
	data.update(overrides)
	return data


class RegistrationTests(TestCase):
	def test_student_registration_creates_hashed_student_and_redirects(self):
		response = self.client.post(reverse("register_ui"), student_registration_data())
		self.assertRedirects(response, reverse("login_ui"))
		user = User.objects.get(username="asha_student")
		self.assertEqual(user.role, User.Role.STUDENT)
		self.assertTrue(user.check_password(STRONG_PASSWORD))
		self.assertNotEqual(user.password, STRONG_PASSWORD)
		self.assertFalse(user.is_staff)
		self.assertFalse(user.is_superuser)
		self.assertEqual(user.phone_number, "+91 98765 43210")

	def test_public_student_registration_cannot_assign_privileges(self):
		data = student_registration_data(role="admin", teacher_status="approved", is_staff="on", is_superuser="on")
		self.client.post(reverse("register_ui"), data)
		user = User.objects.get(username="asha_student")
		self.assertEqual(user.role, User.Role.STUDENT)
		self.assertEqual(user.teacher_status, User.TeacherStatus.NOT_APPLICABLE)
		self.assertFalse(user.is_staff)
		self.assertFalse(user.is_superuser)

	def test_duplicate_username_is_rejected_case_insensitively(self):
		User.objects.create_user(username="asha_student", email="other@example.test", password=STRONG_PASSWORD)
		response = self.client.post(reverse("register_ui"), student_registration_data(username="ASHA_STUDENT"))
		self.assertEqual(response.status_code, 200)
		self.assertIn("username", response.context["form"].errors)
		self.assertEqual(User.objects.count(), 1)

	def test_duplicate_email_is_rejected_case_insensitively(self):
		User.objects.create_user(username="existing", email="asha@example.test", password=STRONG_PASSWORD)
		response = self.client.post(reverse("register_ui"), student_registration_data(email="ASHA@EXAMPLE.TEST"))
		self.assertEqual(response.status_code, 200)
		self.assertIn("email", response.context["form"].errors)
		self.assertEqual(User.objects.count(), 1)

	def test_invalid_email_and_password_mismatch_are_rejected(self):
		bad_email = self.client.post(reverse("register_ui"), student_registration_data(email="not-an-email"))
		self.assertIn("email", bad_email.context["form"].errors)
		mismatch = self.client.post(reverse("register_ui"), student_registration_data(password2="different-password"))
		self.assertIn("password2", mismatch.context["form"].errors)
		self.assertEqual(User.objects.count(), 0)

	def test_weak_password_is_rejected_by_django_validators(self):
		response = self.client.post(reverse("register_ui"), student_registration_data(
			password1="password",
			password2="password",
		))
		self.assertEqual(response.status_code, 200)
		self.assertIn("password2", response.context["form"].errors)
		self.assertEqual(User.objects.count(), 0)

	def test_registration_requires_csrf_token(self):
		client = Client(enforce_csrf_checks=True)
		response = client.post(reverse("register_ui"), student_registration_data())
		self.assertEqual(response.status_code, 403)

	def test_teacher_registration_is_pending_and_not_privileged(self):
		data = teacher_registration_data(role="admin", teacher_status="approved", is_staff="on")
		response = self.client.post(reverse("register_teacher"), data)
		self.assertRedirects(response, reverse("login_ui"))
		teacher = User.objects.get(username="tejas_teacher")
		self.assertEqual(teacher.role, User.Role.TEACHER)
		self.assertEqual(teacher.teacher_status, User.TeacherStatus.PENDING)
		self.assertFalse(teacher.is_staff)
		self.assertFalse(teacher.is_superuser)


class AuthenticationAndAccessTests(TestCase):
	def create_student(self, username="student", email="student@example.test"):
		return User.objects.create_user(
			username=username,
			email=email,
			password=STRONG_PASSWORD,
			role=User.Role.STUDENT,
		)

	def create_teacher(self, status=User.TeacherStatus.PENDING):
		return User.objects.create_user(
			username=f"teacher_{status or 'none'}",
			email=f"teacher_{status or 'none'}@example.test",
			password=STRONG_PASSWORD,
			role=User.Role.TEACHER,
			teacher_status=status,
		)

	def test_student_login_redirects_to_student_dashboard(self):
		self.create_student()
		response = self.client.post(reverse("login_ui"), {
			"username": "student",
			"password": STRONG_PASSWORD,
		})
		self.assertRedirects(response, reverse("student_dashboard"))
		self.assertTrue(self.client.session.get("_auth_user_id"))

	def test_login_rejects_incorrect_password(self):
		self.create_student()
		response = self.client.post(reverse("login_ui"), {
			"username": "student",
			"password": "incorrect-password",
		})
		self.assertEqual(response.status_code, 200)
		self.assertFalse(self.client.session.get("_auth_user_id"))

	def test_remember_me_controls_session_expiry(self):
		self.create_student()
		self.client.post(reverse("login_ui"), {"username": "student", "password": STRONG_PASSWORD})
		self.assertTrue(self.client.session.get_expire_at_browser_close())
		self.client.logout()
		self.client.post(reverse("login_ui"), {
			"username": "student",
			"password": STRONG_PASSWORD,
			"remember_me": "on",
		})
		self.assertFalse(self.client.session.get_expire_at_browser_close())
		self.assertEqual(self.client.session.get_expiry_age(), 14 * 24 * 60 * 60)

	def test_external_next_url_is_ignored(self):
		self.create_student()
		response = self.client.post(reverse("login_ui"), {
			"username": "student",
			"password": STRONG_PASSWORD,
			"next": "https://attacker.example/",
		})
		self.assertRedirects(response, reverse("student_dashboard"))

	def test_pending_teacher_is_redirected_to_status_and_denied_teacher_tools(self):
		teacher = self.create_teacher()
		response = self.client.post(reverse("login_ui"), {
			"username": teacher.username,
			"password": STRONG_PASSWORD,
		})
		self.assertRedirects(response, reverse("teacher_pending"))
		self.assertEqual(self.client.get(reverse("teacher_pending")).status_code, 200)
		self.assertEqual(self.client.get(reverse("teacher_dashboard")).status_code, 403)

	def test_approved_teacher_can_access_teacher_dashboard(self):
		teacher = self.create_teacher(User.TeacherStatus.APPROVED)
		self.client.force_login(teacher)
		self.assertEqual(self.client.get(reverse("teacher_dashboard")).status_code, 200)

	def test_approved_teacher_login_redirects_to_teacher_dashboard(self):
		teacher = self.create_teacher(User.TeacherStatus.APPROVED)
		response = self.client.post(reverse("login_ui"), {
			"username": teacher.username,
			"password": STRONG_PASSWORD,
		})
		self.assertRedirects(response, reverse("teacher_dashboard"))

	def test_unauthenticated_dashboard_redirects_to_frontend_login(self):
		response = self.client.get(reverse("student_dashboard"))
		self.assertEqual(response.status_code, 302)
		self.assertIn(reverse("login_ui"), response.url)
		self.assertIn("next=", response.url)

	def test_student_cannot_access_teacher_or_admin_dashboard(self):
		self.client.force_login(self.create_student())
		self.assertEqual(self.client.get(reverse("teacher_dashboard")).status_code, 403)
		self.assertEqual(self.client.get(reverse("admin_dashboard")).status_code, 403)

	def test_admin_authority_requires_django_permissions(self):
		ordinary_admin_role = User.objects.create_user(
			username="unprivileged_admin_role",
			email="role@example.test",
			password=STRONG_PASSWORD,
			role=User.Role.ADMIN,
		)
		self.client.force_login(ordinary_admin_role)
		self.assertEqual(self.client.get(reverse("admin_dashboard")).status_code, 403)
		self.client.logout()
		superuser = User.objects.create_superuser(
			username="root_admin",
			email="root@example.test",
			password=STRONG_PASSWORD,
		)
		self.client.force_login(superuser)
		self.assertEqual(self.client.get(reverse("admin_dashboard")).status_code, 200)
		self.assertEqual(self.client.get(reverse("admin:index")).status_code, 200)

	def test_superuser_login_redirects_to_admin_dashboard(self):
		superuser = User.objects.create_superuser(
			username="redirect_admin",
			email="redirect-admin@example.test",
			password=STRONG_PASSWORD,
		)
		response = self.client.post(reverse("login_ui"), {
			"username": superuser.username,
			"password": STRONG_PASSWORD,
		})
		self.assertRedirects(response, reverse("admin_dashboard"))

	def test_logout_requires_post_clears_session_and_protects_dashboard(self):
		self.client.force_login(self.create_student())
		self.assertEqual(self.client.get(reverse("logout")).status_code, 405)
		response = self.client.post(reverse("logout"))
		self.assertRedirects(response, reverse("home"))
		self.assertNotIn("_auth_user_id", self.client.session)
		self.assertEqual(self.client.get(reverse("student_dashboard")).status_code, 302)

	def test_logout_rejects_missing_csrf_token(self):
		client = Client(enforce_csrf_checks=True)
		client.force_login(self.create_student(username="csrf_student"))
		client.get(reverse("home"))
		response = client.post(reverse("logout"))
		self.assertEqual(response.status_code, 403)

	def test_unauthorized_admin_role_cannot_login(self):
		User.objects.create_user(
			username="fake_admin",
			email="fake-admin@example.test",
			password=STRONG_PASSWORD,
			role=User.Role.ADMIN,
		)
		response = self.client.post(reverse("login_ui"), {
			"username": "fake_admin",
			"password": STRONG_PASSWORD,
		})
		self.assertEqual(response.status_code, 200)
		self.assertFalse(self.client.session.get("_auth_user_id"))
		self.assertTrue(response.context["form"].non_field_errors())


class TeacherApprovalTests(TestCase):
	def test_authorized_admin_approves_without_granting_staff_access(self):
		teacher = User.objects.create_user(
			username="pending_teacher",
			email="pending@example.test",
			password=STRONG_PASSWORD,
			role=User.Role.TEACHER,
			teacher_status=User.TeacherStatus.PENDING,
		)
		admin_user = User.objects.create_superuser(
			username="approver",
			email="approver@example.test",
			password=STRONG_PASSWORD,
		)
		self.client.force_login(admin_user)
		response = self.client.post(reverse("admin:accounts_user_changelist"), {
			"action": "approve_teachers",
			"_selected_action": [str(teacher.pk)],
		})
		self.assertEqual(response.status_code, 302)
		teacher.refresh_from_db()
		self.assertEqual(teacher.teacher_status, User.TeacherStatus.APPROVED)
		self.assertFalse(teacher.is_staff)
		self.assertFalse(teacher.is_superuser)

	def test_authorized_admin_can_reject_teacher_application(self):
		teacher = User.objects.create_user(
			username="rejected_teacher",
			email="rejected@example.test",
			password=STRONG_PASSWORD,
			role=User.Role.TEACHER,
			teacher_status=User.TeacherStatus.PENDING,
		)
		admin_user = User.objects.create_superuser(
			username="rejector",
			email="rejector@example.test",
			password=STRONG_PASSWORD,
		)
		self.client.force_login(admin_user)
		response = self.client.post(reverse("admin:accounts_user_changelist"), {
			"action": "reject_teachers",
			"_selected_action": [str(teacher.pk)],
		})
		self.assertEqual(response.status_code, 302)
		teacher.refresh_from_db()
		self.assertEqual(teacher.teacher_status, User.TeacherStatus.REJECTED)
		self.assertFalse(teacher.is_staff)

	def test_staff_without_user_change_permission_cannot_approve_teachers(self):
		teacher = User.objects.create_user(
			username="protected_teacher",
			email="protected@example.test",
			password=STRONG_PASSWORD,
			role=User.Role.TEACHER,
			teacher_status=User.TeacherStatus.PENDING,
		)
		staff_user = User.objects.create_user(
			username="limited_staff",
			email="limited@example.test",
			password=STRONG_PASSWORD,
			is_staff=True,
		)
		self.client.force_login(staff_user)
		response = self.client.post(reverse("admin:accounts_user_changelist"), {
			"action": "approve_teachers",
			"_selected_action": [str(teacher.pk)],
		})
		self.assertEqual(response.status_code, 403)
		teacher.refresh_from_db()
		self.assertEqual(teacher.teacher_status, User.TeacherStatus.PENDING)


class PasswordResetTests(TestCase):
	@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
	def test_password_reset_email_token_changes_password(self):
		user = User.objects.create_user(
			username="reset_student",
			email="reset@example.test",
			password=STRONG_PASSWORD,
		)
		response = self.client.post(reverse("password_reset"), {"email": user.email})
		self.assertRedirects(response, reverse("password_reset_done"))
		self.assertEqual(len(mail.outbox), 1)
		body = mail.outbox[0].body
		match = re.search(r"/reset/([^/]+)/([^/\s]+)", body)
		self.assertIsNotNone(match)
		reset_url = reverse("password_reset_confirm", kwargs={"uidb64": match.group(1), "token": match.group(2)})
		response = self.client.get(reset_url)
		self.assertEqual(response.status_code, 302)
		response = self.client.get(response.url)
		self.assertEqual(response.status_code, 200)
		new_password = "R8!vQ2#cM6@zLp"
		response = self.client.post(response.request["PATH_INFO"], {
			"new_password1": new_password,
			"new_password2": new_password,
		})
		self.assertRedirects(response, reverse("password_reset_complete"))
		user.refresh_from_db()
		self.assertTrue(user.check_password(new_password))

	@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
	def test_unknown_email_uses_same_confirmation_without_sending_email(self):
		response = self.client.post(reverse("password_reset"), {"email": "missing@example.test"})
		self.assertRedirects(response, reverse("password_reset_done"))
		self.assertEqual(len(mail.outbox), 0)

	@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
	def test_reset_confirmation_page_does_not_disclose_unknown_email(self):
		user = User.objects.create_user(
			username="generic_reset",
			email="generic@example.test",
			password=STRONG_PASSWORD,
		)
		known = self.client.post(reverse("password_reset"), {"email": user.email})
		known_page = self.client.get(known.url)
		unknown = self.client.post(reverse("password_reset"), {"email": "missing@example.test"})
		unknown_page = self.client.get(unknown.url)
		self.assertEqual(known_page.content, unknown_page.content)

	@override_settings(PASSWORD_RESET_TIMEOUT=1)
	def test_expired_password_reset_token_is_rejected(self):
		user = User.objects.create_user(
			username="expired_reset",
			email="expired@example.test",
			password=STRONG_PASSWORD,
		)
		created_at = default_token_generator._now()
		with patch.object(default_token_generator, "_now", return_value=created_at):
			token = default_token_generator.make_token(user)
		uid = urlsafe_base64_encode(force_bytes(user.pk))
		reset_url = reverse("password_reset_confirm", kwargs={"uidb64": uid, "token": token})
		with patch.object(default_token_generator, "_now", return_value=created_at + timedelta(seconds=2)):
			response = self.client.get(reset_url)
		self.assertEqual(response.status_code, 200)
		self.assertFalse(response.context["validlink"])

	def test_invalid_reset_token_does_not_show_password_form(self):
		user = User.objects.create_user(
			username="token_student",
			email="token@example.test",
			password=STRONG_PASSWORD,
		)
		uid = urlsafe_base64_encode(force_bytes(user.pk))
		response = self.client.get(reverse("password_reset_confirm", kwargs={"uidb64": uid, "token": "invalid-token"}))
		self.assertEqual(response.status_code, 200)
		self.assertFalse(response.context["validlink"])


class ProfileTests(TestCase):
	def test_profile_can_update_allowed_fields_but_not_role_or_privileges(self):
		user = User.objects.create_user(
			username="profile_student",
			email="profile@example.test",
			password=STRONG_PASSWORD,
			role=User.Role.STUDENT,
		)
		self.client.force_login(user)
		response = self.client.post(reverse("profile"), {
			"first_name": "Updated",
			"last_name": "Student",
			"email": "profile@example.test",
			"phone_number": "+1 555 123 4567",
			"department": "Computer Science",
			"semester": "5",
			"qualification": "Attempted privilege edit",
			"role": User.Role.ADMIN,
			"teacher_status": User.TeacherStatus.APPROVED,
			"is_staff": "on",
			"is_superuser": "on",
		})
		self.assertRedirects(response, reverse("profile"))
		user.refresh_from_db()
		self.assertEqual(user.first_name, "Updated")
		self.assertEqual(user.department, "Computer Science")
		self.assertEqual(user.semester, "5")
		self.assertEqual(user.role, User.Role.STUDENT)
		self.assertEqual(user.teacher_status, User.TeacherStatus.NOT_APPLICABLE)
		self.assertFalse(user.is_staff)
		self.assertFalse(user.is_superuser)

	def test_profile_accepts_valid_image_and_rejects_non_image(self):
		user = User.objects.create_user(
			username="image_student",
			email="image@example.test",
			password=STRONG_PASSWORD,
		)
		self.client.force_login(user)
		profile_data = {
			"first_name": "Image",
			"last_name": "Student",
			"email": user.email,
			"phone_number": "",
			"department": "",
			"semester": "",
			"qualification": "",
		}
		image_bytes = BytesIO()
		Image.new("RGB", (8, 8), color=(20, 90, 130)).save(image_bytes, format="PNG")
		valid_image = SimpleUploadedFile("profile.png", image_bytes.getvalue(), content_type="image/png")
		with TemporaryDirectory() as media_root, override_settings(MEDIA_ROOT=media_root):
			response = self.client.post(reverse("profile"), {**profile_data, "profile_picture": valid_image})
			self.assertRedirects(response, reverse("profile"))
			user.refresh_from_db()
			self.assertTrue(user.profile_picture.name.startswith("profiles/"))
			invalid_image = SimpleUploadedFile("not-an-image.txt", b"plain text", content_type="text/plain")
			response = self.client.post(reverse("profile"), {**profile_data, "profile_picture": invalid_image})
			self.assertEqual(response.status_code, 200)
			self.assertIn("profile_picture", response.context["form"].errors)

	def test_profile_image_size_limit_is_enforced(self):
		oversized_image = SimpleNamespace(size=5 * 1024 * 1024 + 1)
		with self.assertRaises(ValidationError):
			validate_profile_image_size(oversized_image)
