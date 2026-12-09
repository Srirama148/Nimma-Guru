from django.urls import path

from . import views


app_name = "ai_notes"

urlpatterns = [
	path("", views.notes_home, name="notes"),
	path("generate/", views.generate_note, name="notes_generate"),
	path("history/", views.notes_history, name="notes_history"),
	path("<int:pk>/", views.note_detail, name="notes_detail"),
	path("<int:pk>/delete/", views.delete_note, name="notes_delete"),
]
