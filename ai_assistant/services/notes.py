from django.conf import settings
from django.core.exceptions import PermissionDenied

from ai_assistant.models import AIGeneratedNote, DocumentChunk
from materials.models import StudyMaterial

from .ai_service import get_ai_service
from .context_builder import build_context
from .exceptions import AIServiceError
from .pdf_processor import PDFChunk
from .prompt_templates import notes_prompt
from .retrieval import authorized_pdf_materials, ensure_material_indexed


def generate_notes(material, note_type, user):
	if note_type not in AIGeneratedNote.NoteType.values:
		raise AIServiceError("Choose a valid notes type.", category="invalid_request")
	if not isinstance(material, StudyMaterial):
		raise AIServiceError("Select a valid PDF study material.", category="invalid_material")
	if (
		not getattr(user, "is_authenticated", False)
		or not getattr(user, "is_active", False)
		or getattr(user, "role", None) != "student"
	):
		raise PermissionDenied

	authorized_material = authorized_pdf_materials(user, material.course_id).filter(
		pk=material.pk,
	).first()
	if authorized_material is None:
		raise PermissionDenied

	ensure_material_indexed(authorized_material)
	chunks = [
		PDFChunk(
			source_title=authorized_material.title,
			page_start=chunk.page_number,
			page_end=chunk.page_number,
			text=chunk.text,
		)
		for chunk in DocumentChunk.objects.filter(
			study_material=authorized_material,
		).order_by("page_number", "chunk_index")
	]
	if not chunks:
		raise AIServiceError(
			"No readable text was found in this study material.",
			category="empty_context",
		)

	service = get_ai_service()
	context_limit = int(getattr(settings, "AI_RAG_CONTEXT_TOKENS", 5000))
	if context_limit <= 0:
		raise AIServiceError("The AI context limit must be positive.", category="configuration")
	context = build_context(chunks, max_tokens=context_limit)
	if sum(len(chunk.text) for chunk in chunks) <= context_limit * 4:
		generated_content = _generate(service, context.text, note_type)
	else:
		summaries = _summarize_hierarchically(service, chunks, note_type, context_limit)
		final_context = build_context(summaries, max_tokens=context_limit)
		generated_content = _generate(service, final_context.text, note_type)

	if not generated_content.strip():
		raise AIServiceError(
			"The AI model returned empty notes. Please try again.",
			category="invalid_response",
		)
	return AIGeneratedNote.objects.create(
		user=user,
		study_material=authorized_material,
		note_type=note_type,
		title=(
			f"{authorized_material.title} - "
			f"{AIGeneratedNote.NoteType(note_type).label}"
		)[:200],
		generated_content=generated_content.strip(),
		provider=service.configuration.provider,
	)


def _generate(service, context, note_type):
	prompt = notes_prompt(context, note_type)
	return service.generate_text(
		prompt.user_prompt,
		system_instruction=prompt.system_instruction,
	)


def _summarize_hierarchically(service, chunks, note_type, context_limit):
	char_limit = context_limit * 4
	groups = []
	current = []
	current_size = 0
	for chunk in chunks:
		chunk_size = len(chunk.text) + len(chunk.source_title) + 40
		if current and current_size + chunk_size > char_limit:
			groups.append(current)
			current = []
			current_size = 0
		current.append(chunk)
		current_size += chunk_size
	if current:
		groups.append(current)

	summaries = []
	for group in groups:
		context = build_context(group, max_tokens=context_limit)
		prompt = notes_prompt(context, note_type, intermediate=True)
		summary = service.generate_text(
			prompt.user_prompt,
			system_instruction=prompt.system_instruction,
		)
		if not summary.strip():
			raise AIServiceError(
				"The AI model returned an empty summary. Please try again.",
				category="invalid_response",
			)
		summaries.append(PDFChunk(
			source_title=chunks[0].source_title,
			page_start=group[0].page_start,
			page_end=group[-1].page_end,
			text=summary.strip(),
		))

	while len(summaries) > 1 and sum(len(chunk.text) for chunk in summaries) > char_limit:
		reduced = []
		for start in range(0, len(summaries), 2):
			group = summaries[start:start + 2]
			context = build_context(group, max_tokens=context_limit)
			prompt = notes_prompt(context, note_type, intermediate=True)
			summary = service.generate_text(
				prompt.user_prompt,
				system_instruction=prompt.system_instruction,
			)
			if not summary.strip():
				raise AIServiceError(
					"The AI model returned an empty summary. Please try again.",
					category="invalid_response",
				)
			reduced.append(PDFChunk(
				source_title=group[0].source_title,
				page_start=group[0].page_start,
				page_end=group[-1].page_end,
				text=summary.strip(),
			))
		if len(reduced) >= len(summaries):
			raise AIServiceError(
				"The document is too large to summarize within the configured context limit.",
				category="context_length",
			)
		summaries = reduced
	return summaries
