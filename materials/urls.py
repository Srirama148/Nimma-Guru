from django.urls import path

from . import views


app_name = "materials"

urlpatterns = [
	path("", views.material_list, name="list"),
	path("upload/", views.material_create, name="create"),
	path("my-materials/", views.teacher_materials, name="teacher_materials"),
	path("<int:pk>/", views.material_detail, name="detail"),
	path("<int:pk>/edit/", views.material_edit, name="edit"),
	path("<int:pk>/delete/", views.material_delete, name="delete"),
	path("<int:pk>/view/", views.material_view, name="view"),
	path("<int:pk>/stream/", views.material_stream, name="stream"),
	path("<int:pk>/download/", views.material_download, name="download"),
]