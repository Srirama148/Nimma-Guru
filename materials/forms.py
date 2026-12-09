from django import forms

from courses.models import Course, Subject

from .models import StudyMaterial


class PrivateClearableFileInput(forms.ClearableFileInput):
	template_name = "materials/widgets/clearable_file_input.html"

	def is_initial(self, value):
		return bool(value and getattr(value, "name", ""))


class StudyMaterialForm(forms.ModelForm):
	class Meta:
		model = StudyMaterial
		fields = (
			"title", "description", "course", "subject", "semester", "order", "material_type",
			"pdf_file", "video_file", "video_url", "status",
		)
		widgets = {
			"title": forms.TextInput(attrs={"class": "form-control", "maxlength": 200}),
			"description": forms.Textarea(attrs={"class": "form-control", "rows": 5}),
			"course": forms.Select(attrs={"class": "form-select", "data-course-select": "true"}),
			"subject": forms.Select(attrs={"class": "form-select", "data-subject-select": "true"}),
			"semester": forms.Select(attrs={"class": "form-select", "data-semester-select": "true"}),
			"order": forms.NumberInput(attrs={"class": "form-control", "min": 0}),
			"material_type": forms.Select(attrs={"class": "form-select", "data-material-type": "true"}),
			"pdf_file": PrivateClearableFileInput(attrs={"class": "form-control", "accept": ".pdf,application/pdf"}),
			"video_file": PrivateClearableFileInput(attrs={"class": "form-control", "accept": ".mp4,video/mp4"}),
			"video_url": forms.URLInput(attrs={"class": "form-control", "placeholder": "https://www.youtube.com/watch?v=..."}),
			"status": forms.Select(attrs={"class": "form-select"}),
		}

	def __init__(self, *args, teacher, **kwargs):
		super().__init__(*args, **kwargs)
		self.teacher = teacher
		self.owned_courses = Course.objects.filter(teacher=teacher).select_related("subject").order_by("title")
		self.fields["course"].queryset = self.owned_courses
		self.fields["course"].empty_label = "Select a course"
		self.fields["subject"].queryset = Subject.objects.filter(
			pk__in=self.owned_courses.values("subject_id"),
		).order_by("department", "semester", "name")
		self.fields["subject"].empty_label = "Select a subject"
		self.fields["semester"].help_text = "Semester must match the selected course subject."
		for name in ("pdf_file", "video_file", "video_url"):
			self.fields[name].required = False
		self.fields["pdf_file"].help_text = "PDF only, maximum 20 MB."
		self.fields["video_file"].help_text = "MP4 only, maximum 100 MB."
		if self.instance and self.instance.pk:
			self.initial.setdefault("subject", self.instance.subject_id)
			self.initial.setdefault("semester", self.instance.semester)

	def clean(self):
		cleaned_data = super().clean()
		course = cleaned_data.get("course")
		subject = cleaned_data.get("subject")
		semester = cleaned_data.get("semester")
		material_type = cleaned_data.get("material_type")

		if course and subject and subject.pk != course.subject_id:
			self.add_error("subject", "Select the subject assigned to this course.")
		if course and semester and semester != course.subject.semester:
			self.add_error("semester", "Semester must match the selected course subject.")
		if material_type == StudyMaterial.MaterialType.PDF:
			old_video_url = self.instance.video_url if self.instance and self.instance.pk else ""
			new_video_url = cleaned_data.get("video_url")
			if self.files.get("video_file") or (new_video_url and new_video_url != old_video_url):
				self.add_error("material_type", "PDF materials cannot include video content.")
			else:
				cleaned_data["video_file"] = False
				cleaned_data["video_url"] = ""
		elif material_type == StudyMaterial.MaterialType.VIDEO:
			if self.files.get("pdf_file"):
				self.add_error("material_type", "Video materials cannot include a PDF file.")
			else:
				cleaned_data["pdf_file"] = False

		return cleaned_data