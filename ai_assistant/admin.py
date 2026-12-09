from django.contrib import admin

from .models import ChatConversation, ChatMessage, ChatSource, DocumentChunk


@admin.register(ChatConversation)
class ChatConversationAdmin(admin.ModelAdmin):
	list_display = ("title", "user", "course", "created_at", "updated_at")
	search_fields = ("title", "user__username", "user__email")
	list_filter = ("created_at", "updated_at")
	readonly_fields = ("created_at", "updated_at")


@admin.register(ChatMessage)
class ChatMessageAdmin(admin.ModelAdmin):
	list_display = ("conversation", "role", "provider", "model_name", "created_at")
	search_fields = ("content", "conversation__title")
	list_filter = ("role", "provider", "created_at")
	readonly_fields = ("created_at",)


@admin.register(ChatSource)
class ChatSourceAdmin(admin.ModelAdmin):
	list_display = ("message", "study_material", "page_number", "created_at")
	search_fields = ("study_material__title",)
	readonly_fields = ("created_at",)


@admin.register(DocumentChunk)
class DocumentChunkAdmin(admin.ModelAdmin):
	list_display = ("study_material", "page_number", "chunk_index", "updated_at")
	search_fields = ("study_material__title", "text")
	readonly_fields = ("created_at", "updated_at")
