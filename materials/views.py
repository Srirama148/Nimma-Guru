import re

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import F, Q
from django.http import FileResponse, Http404, HttpResponse, StreamingHttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.text import slugify
from django.views.decorators.clickjacking import xframe_options_sameorigin

from accounts.decorators import has_admin_access, role_required
from accounts.models import User
from courses.models import Course, Subject

from .forms import StudyMaterialForm
from .models import StudyMaterial
from .permissions import get_accessible_material
from .storage import is_safe_material_name


def _get_accessible_material(request, pk):
	return get_accessible_material(request.user, pk)


def _open_material_file(field, folder, suffix):
	name = field.name
	if not is_safe_material_name(name, folder, suffix):
		raise Http404("Material file not found.")
	try:
		return field.storage.open(name, "rb")
	except (FileNotFoundError, OSError, ValueError) as error:
		raise Http404("Material file not found.") from error


@login_required
def material_list(request):
	materials = StudyMaterial.objects.filter(status=StudyMaterial.Status.PUBLISHED).select_related(
		"course", "subject", "uploaded_by",
	)
	if has_admin_access(request.user):
		materials = StudyMaterial.objects.all().select_related("course", "subject", "uploaded_by")
	elif request.user.role == User.Role.TEACHER and request.user.teacher_status == User.TeacherStatus.APPROVED:
		materials = StudyMaterial.objects.filter(
			Q(status=StudyMaterial.Status.PUBLISHED) | Q(course__teacher=request.user),
		).select_related("course", "subject", "uploaded_by")
	visible_materials = materials

	search = request.GET.get("q", "").strip()
	department = request.GET.get("department", "")
	semester = request.GET.get("semester", "")
	subject = request.GET.get("subject", "")
	course = request.GET.get("course", "")
	material_type = request.GET.get("type", "")
	if search:
		materials = materials.filter(Q(title__icontains=search) | Q(description__icontains=search))
	if department:
		materials = materials.filter(subject__department=department)
	if semester.isdigit() and 1 <= int(semester) <= 8:
		materials = materials.filter(semester=semester)
	if subject.isdigit():
		materials = materials.filter(subject_id=subject)
	if course.isdigit():
		materials = materials.filter(course_id=course)
	if material_type in StudyMaterial.MaterialType.values:
		materials = materials.filter(material_type=material_type)

	page = Paginator(materials, 12).get_page(request.GET.get("page"))
	return render(request, "materials/material_list.html", {
		"materials": page,
		"departments": Subject.objects.filter(
			study_materials__in=visible_materials,
		).order_by().values_list("department", flat=True).distinct(),
		"subjects": Subject.objects.filter(
			study_materials__in=visible_materials,
		).order_by("department", "semester", "name").distinct(),
		"courses": Course.objects.filter(
			study_materials__in=visible_materials,
		).order_by("title").distinct(),
		"semester_choices": Subject.SEMESTER_CHOICES,
		"material_type_choices": StudyMaterial.MaterialType.choices,
		"filters": {"q": search, "department": department, "semester": semester, "subject": subject, "course": course, "type": material_type},
	})


@login_required
def material_detail(request, pk):
	material = _get_accessible_material(request, pk)
	return render(request, "materials/material_detail.html", {"material": material})


@role_required(User.Role.TEACHER)
def material_create(request):
	if request.method == "POST":
		form = StudyMaterialForm(request.POST, request.FILES, teacher=request.user)
		if form.is_valid():
			material = form.save(commit=False)
			material.uploaded_by = request.user
			material.save()
			messages.success(request, "Study material uploaded successfully.")
			return redirect("materials:detail", pk=material.pk)
	else:
		form = StudyMaterialForm(teacher=request.user)
	return render(request, "materials/material_form.html", {
		"form": form,
		"page_title": "Upload Study Material",
		"submit_label": "Upload material",
		"course_metadata": list(form.owned_courses.values(
			"pk", "title", "subject_id", "subject__name", "subject__department", "subject__semester",
		)),
	})


@role_required(User.Role.TEACHER)
def teacher_materials(request):
	materials = StudyMaterial.objects.filter(course__teacher=request.user).select_related(
		"course", "subject",
	)
	search = request.GET.get("q", "").strip()
	course_id = request.GET.get("course", "")
	subject_id = request.GET.get("subject", "")
	material_type = request.GET.get("type", "")
	if search:
		materials = materials.filter(Q(title__icontains=search) | Q(description__icontains=search))
	if course_id.isdigit():
		materials = materials.filter(course_id=course_id)
	if subject_id.isdigit():
		materials = materials.filter(subject_id=subject_id)
	if material_type in StudyMaterial.MaterialType.values:
		materials = materials.filter(material_type=material_type)
	page = Paginator(materials, 12).get_page(request.GET.get("page"))
	return render(request, "materials/teacher_materials.html", {
		"materials": page,
		"courses": request.user.created_courses.order_by("title"),
		"subjects": Subject.objects.filter(courses__teacher=request.user).distinct().order_by("name"),
		"material_type_choices": StudyMaterial.MaterialType.choices,
		"filters": {"q": search, "course": course_id, "subject": subject_id, "type": material_type},
	})


@role_required(User.Role.TEACHER)
def material_edit(request, pk):
	material = get_object_or_404(StudyMaterial, pk=pk, course__teacher=request.user)
	if request.method == "POST":
		form = StudyMaterialForm(request.POST, request.FILES, instance=material, teacher=request.user)
		if form.is_valid():
			form.save()
			messages.success(request, "Study material updated successfully.")
			return redirect("materials:detail", pk=material.pk)
	else:
		form = StudyMaterialForm(instance=material, teacher=request.user)
	return render(request, "materials/material_form.html", {
		"form": form,
		"material": material,
		"page_title": "Edit Study Material",
		"submit_label": "Save changes",
		"course_metadata": list(form.owned_courses.values(
			"pk", "title", "subject_id", "subject__name", "subject__department", "subject__semester",
		)),
	})


@role_required(User.Role.TEACHER)
def material_delete(request, pk):
	material = get_object_or_404(StudyMaterial, pk=pk, course__teacher=request.user)
	if request.method == "POST":
		material.delete()
		messages.success(request, "Study material deleted.")
		return redirect("materials:teacher_materials")
	return render(request, "materials/material_delete.html", {"material": material})


@login_required
def material_view(request, pk):
	material = _get_accessible_material(request, pk)
	if material.material_type == StudyMaterial.MaterialType.PDF:
		return render(request, "materials/pdf_viewer.html", {"material": material})
	return render(request, "materials/video_player.html", {"material": material})


@login_required
@xframe_options_sameorigin
def material_stream(request, pk):
	material = _get_accessible_material(request, pk)
	if material.material_type == StudyMaterial.MaterialType.PDF:
		field, folder, suffix, content_type = material.pdf_file, "pdfs", "pdf", "application/pdf"
	else:
		field, folder, suffix, content_type = material.video_file, "videos", "mp4", "video/mp4"
	if not field:
		raise Http404("Material file not found.")
	file_handle = _open_material_file(field, folder, suffix)
	file_size = field.size
	range_header = request.headers.get("Range")
	if not range_header:
		response = FileResponse(file_handle, content_type=content_type)
		response["Accept-Ranges"] = "bytes"
		return response

	match = re.fullmatch(r"bytes=(\d*)-(\d*)", range_header.strip())
	if not match or file_size == 0:
		file_handle.close()
		return HttpResponse(status=416, headers={"Content-Range": f"bytes */{file_size}"})
	first, last = match.groups()
	if first:
		start = int(first)
		end = int(last) if last else file_size - 1
	else:
		suffix_length = int(last or 0)
		start = max(file_size - suffix_length, 0)
		end = file_size - 1
	if start >= file_size or end < start:
		file_handle.close()
		return HttpResponse(status=416, headers={"Content-Range": f"bytes */{file_size}"})
	end = min(end, file_size - 1)
	file_handle.seek(start)
	remaining = end - start + 1

	def read_range():
		bytes_left = remaining
		with file_handle:
			while bytes_left:
				chunk = file_handle.read(min(64 * 1024, bytes_left))
				if not chunk:
					break
				bytes_left -= len(chunk)
				yield chunk

	ranged_response = StreamingHttpResponse(read_range(), status=206, content_type=content_type)
	ranged_response["Accept-Ranges"] = "bytes"
	ranged_response["Content-Range"] = f"bytes {start}-{end}/{file_size}"
	ranged_response["Content-Length"] = str(remaining)
	return ranged_response


@login_required
def material_download(request, pk):
	material = _get_accessible_material(request, pk)
	if material.material_type != StudyMaterial.MaterialType.PDF or not material.pdf_file:
		raise Http404("PDF file not found.")
	file_handle = _open_material_file(material.pdf_file, "pdfs", "pdf")
	StudyMaterial.objects.filter(pk=material.pk).update(download_count=F("download_count") + 1)
	filename = f"{slugify(material.title) or 'study-material'}.pdf"
	return FileResponse(file_handle, as_attachment=True, filename=filename, content_type="application/pdf")
