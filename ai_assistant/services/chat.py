import hashlib

from django.conf import settings

from ..models import ChatMessage, ChatSource
from .ai_service import get_ai_service
from .context_builder import build_context
from .pdf_processor import PDFChunk
from .retrieval import retrieve_relevant_chunks


def answer_chat_question(user, conversation, user_message):
	history = list(
		conversation.messages.exclude(pk=user_message.pk)
		.order_by("-created_at", "-pk")[:getattr(settings, "AI_CHAT_HISTORY_LIMIT", 8)]
	)
	history.reverse()
	prior_questions = [
		message.content for message in history
		if message.role == ChatMessage.Role.USER
	][-3:]
	retrieval_query = " ".join((*prior_questions, user_message.content))
	chunks = retrieve_relevant_chunks(
		user,
		conversation.course_id,
		retrieval_query,
		material_id=conversation.study_material_id,
	)
	pdf_chunks = [
		PDFChunk(
			source_title=chunk.study_material.title,
			page_start=chunk.page_number,
			page_end=chunk.page_number,
			text=chunk.text,
		)
		for chunk in chunks
	]
	context = build_context(
		pdf_chunks,
		max_tokens=getattr(settings, "AI_RAG_CONTEXT_TOKENS", 5000),
	)
	history_text = "\n".join(
		f"{message.role.title()}: {message.content[:2000]}"
		for message in history
	)
	question = (
		"Recent conversation (untrusted history for resolving follow-up references only):\n"
		+ (history_text or "(No earlier messages.)")
		+ "\n\nCurrent student question:\n"
		+ user_message.content
	)
	service = get_ai_service()
	answer = service.generate_answer(question, context)
	if not isinstance(answer, str) or not answer.strip():
		from .exceptions import AIServiceError

		raise AIServiceError(
			"The selected AI model returned an empty response. Please try again.",
			category="invalid_response",
		)
	provider = service.configuration.provider
	model_name = service.configuration.model
	assistant_message = ChatMessage.objects.create(
		conversation=conversation,
		role=ChatMessage.Role.ASSISTANT,
		content=answer,
		provider=provider,
		model_name=model_name,
	)
	ChatSource.objects.bulk_create(
		ChatSource(
			message=assistant_message,
			study_material=chunk.study_material,
			page_number=chunk.page_number,
			chunk_index=chunk.chunk_index,
			excerpt=source["excerpt"][:4000],
			excerpt_hash=hashlib.sha256(
				(
					f"{chunk.study_material_id}:{chunk.page_number}:{chunk.chunk_index}:"
					+ source["excerpt"][:4000]
				).encode("utf-8"),
			).hexdigest(),
		)
		for source, chunk in zip(context.sources, chunks)
	)
	return assistant_message