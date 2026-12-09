from django import forms
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm
from django.core.exceptions import ValidationError

from .models import User


class BootstrapFormMixin:
	def __init__(self, *args, **kwargs):
		super().__init__(*args, **kwargs)
		for field in self.fields.values():
			widget_class = "form-check-input" if isinstance(field.widget, forms.CheckboxInput) else "form-control"
			field.widget.attrs["class"] = f"{field.widget.attrs.get('class', '')} {widget_class}".strip()


class RegistrationFormBase(BootstrapFormMixin, UserCreationForm):
	first_name = forms.CharField(max_length=150, label="First name")
	last_name = forms.CharField(max_length=150, label="Last name")
	email = forms.EmailField(label="Email address")

	class Meta(UserCreationForm.Meta):
		model = User
		fields = ("first_name", "last_name", "username", "email")

	def clean_username(self):
		username = self.cleaned_data["username"].strip()
		if User.objects.filter(username__iexact=username).exists():
			raise ValidationError("An account with this username already exists.")
		return username

	def clean_email(self):
		email = self.cleaned_data["email"].strip().lower()
		if User.objects.filter(email__iexact=email).exists():
			raise ValidationError("An account with this email address already exists.")
		return email

class StudentRegistrationForm(RegistrationFormBase):
	phone_number = forms.CharField(max_length=20, required=False, label="Phone number")
	semester = forms.CharField(max_length=30, required=False)
	department = forms.CharField(max_length=100, required=False)

	class Meta(RegistrationFormBase.Meta):
		fields = RegistrationFormBase.Meta.fields + ("phone_number", "semester", "department")

	def save(self, commit=True):
		user = super().save(commit=False)
		user.role = User.Role.STUDENT
		user.teacher_status = User.TeacherStatus.NOT_APPLICABLE
		user.is_staff = False
		user.is_superuser = False
		if commit:
			user.save()
		return user


class TeacherRegistrationForm(RegistrationFormBase):
	department = forms.CharField(max_length=100)
	qualification = forms.CharField(max_length=150)

	class Meta(RegistrationFormBase.Meta):
		fields = RegistrationFormBase.Meta.fields + ("department", "qualification")

	def save(self, commit=True):
		user = super().save(commit=False)
		user.role = User.Role.TEACHER
		user.teacher_status = User.TeacherStatus.PENDING
		user.is_staff = False
		user.is_superuser = False
		if commit:
			user.save()
		return user


class RememberMeAuthenticationForm(BootstrapFormMixin, AuthenticationForm):
	remember_me = forms.BooleanField(required=False, label="Remember me")


class ProfileForm(BootstrapFormMixin, forms.ModelForm):
	email = forms.EmailField(required=True)

	class Meta:
		model = User
		fields = (
			"first_name",
			"last_name",
			"email",
			"phone_number",
			"department",
			"semester",
			"qualification",
			"profile_picture",
		)

	def clean_email(self):
		email = self.cleaned_data["email"].strip().lower()
		if User.objects.filter(email__iexact=email).exclude(pk=self.instance.pk).exists():
			raise ValidationError("Another account already uses this email address.")
		return email

