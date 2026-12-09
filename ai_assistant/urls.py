from django.urls import path

from . import views


app_name = "ai_assistant"

urlpatterns = [
	path("notes/", views.notes_home, name="notes"),
	path("notes/generate/", views.generate_note, name="notes_generate"),
	path("notes/history/", views.notes_history, name="notes_history"),
	path("notes/<int:pk>/", views.note_detail, name="notes_detail"),
	path("notes/<int:pk>/delete/", views.delete_note, name="notes_delete"),
	path("", views.chat_home, name="chat"),
	path("new/", views.new_chat, name="new"),
	path("history/", views.conversation_history, name="history"),
	path("<int:conversation_id>/", views.conversation_detail, name="conversation"),
	path("<int:conversation_id>/send/", views.send_message, name="send"),
	path("<int:conversation_id>/clear/", views.clear_conversation, name="clear"),
	path("<int:conversation_id>/delete/", views.delete_conversation, name="delete"),
]
