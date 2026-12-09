from django import forms

from .models import Course


class CourseForm(forms.ModelForm):
	class Meta:
		model = Course
		fields = (
			"title",
			"description",
			"category",
			"subject",
			"difficulty_level",
			"duration",
			"thumbnail",
			"status",
		)
		widgets = {
			"title": forms.TextInput(attrs={"class": "form-control", "autocomplete": "off"}),
			"description": forms.Textarea(attrs={"class": "form-control", "rows": 6}),
			"category": forms.Select(attrs={"class": "form-select"}),
			"subject": forms.Select(attrs={"class": "form-select", "data-subject-select": "true"}),
			"difficulty_level": forms.Select(attrs={"class": "form-select"}),
			"duration": forms.TextInput(attrs={"class": "form-control", "placeholder": "For example, 8 weeks or 24 hours"}),
			"thumbnail": forms.ClearableFileInput(attrs={"class": "form-control", "accept": "image/jpeg,image/png,image/webp"}),
			"status": forms.Select(attrs={"class": "form-select"}),
		}

	def __init__(self, *args, **kwargs):
		super().__init__(*args, **kwargs)
		self.fields["category"].queryset = self.fields["category"].queryset.order_by("name")
		self.fields["subject"].queryset = self.fields["subject"].queryset.order_by(
			"department", "semester", "name",
		)
		for field in self.fields.values():
			field.widget.attrs.setdefault("class", "form-control")
		self.fields["thumbnail"].required = False
		self.fields["thumbnail"].help_text = "JPEG, PNG or WebP; maximum 5 MB."
		self.fields["subject"].help_text = "Department and semester are taken from the selected subject."
