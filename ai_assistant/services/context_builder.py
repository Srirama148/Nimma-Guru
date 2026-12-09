from dataclasses import dataclass

from .pdf_processor import PDFChunk


@dataclass(frozen=True)
class BuiltContext:
	text: str
	sources: tuple


def build_context(chunks, *, max_tokens, chars_per_token=4):
	if max_tokens <= 0 or chars_per_token <= 0:
		raise ValueError("Context token limit and chars_per_token must be positive.")
	char_limit = max_tokens * chars_per_token
	parts = []
	sources = []
	used = 0
	for chunk in chunks:
		if not isinstance(chunk, PDFChunk):
			raise TypeError("Context chunks must be PDFChunk instances.")
		label = f"[Source: {chunk.source_title}, page {chunk.page_start}"
		if chunk.page_end != chunk.page_start:
			label += f"-{chunk.page_end}"
		label += "]\n"
		separator = "\n\n" if parts else ""
		remaining = char_limit - used - len(separator) - len(label)
		if remaining <= 0:
			break
		text = chunk.text[:remaining]
		parts.append(f"{label}{text}")
		used += len(separator) + len(label) + len(text)
		sources.append({
			"title": chunk.source_title,
			"page_start": chunk.page_start,
			"page_end": chunk.page_end,
			"excerpt": text,
		})
		if len(text) < len(chunk.text):
			break
	return BuiltContext(text="\n\n".join(parts), sources=tuple(sources))
