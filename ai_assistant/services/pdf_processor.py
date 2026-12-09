import re
from dataclasses import dataclass

import pymupdf
from django.conf import settings

from materials.models import StudyMaterial
from materials.storage import is_safe_material_name

from .exceptions import PDFProcessingError


@dataclass(frozen=True)
class PDFPage:
	page_number: int
	text: str


@dataclass(frozen=True)
class PDFDocument:
	title: str
	pages: tuple


@dataclass(frozen=True)
class PDFChunk:
	source_title: str
	page_start: int
	page_end: int
	text: str


def clean_pdf_text(text):
	text = text.replace("\r\n", "\n").replace("\r", "\n")
	lines = [re.sub(r"[^\S\n]+", " ", line).strip() for line in text.split("\n")]
	return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def extract_pdf_text(material):
	if material.material_type != StudyMaterial.MaterialType.PDF or not material.pdf_file:
		raise PDFProcessingError("This study material does not contain a PDF.", category="invalid_pdf")
	field = material.pdf_file
	if not is_safe_material_name(field.name, "pdfs", "pdf"):
		raise PDFProcessingError(
			"The study material PDF is unavailable or invalid.", category="invalid_pdf",
		)
	max_size = int(getattr(settings, "MATERIAL_PDF_MAX_SIZE", 20 * 1024 * 1024))
	if field.size <= 0:
		raise PDFProcessingError("The PDF file is empty.", category="empty_pdf")
	if field.size > max_size:
		raise PDFProcessingError(
			"This PDF is too large to process safely. Use a smaller document.",
			category="context_length",
		)
	try:
		with field.storage.open(field.name, "rb") as source:
			content = source.read(max_size + 1)
	except (FileNotFoundError, OSError, ValueError) as error:
		raise PDFProcessingError(
			"The study material PDF could not be opened.", category="invalid_pdf",
		) from error
	if len(content) > max_size:
		raise PDFProcessingError(
			"This PDF is too large to process safely. Use a smaller document.",
			category="context_length",
		)
	try:
		document = pymupdf.open(stream=content, filetype="pdf")
	except (pymupdf.FileDataError, ValueError, RuntimeError) as error:
		raise PDFProcessingError(
			"The study material is not a readable PDF or is corrupted.",
			category="invalid_pdf",
		) from error
	try:
		if document.needs_pass:
			raise PDFProcessingError(
				"This PDF is password-protected and cannot be processed.",
				category="invalid_pdf",
			)
		max_pages = int(getattr(settings, "AI_PDF_MAX_PAGES", 500))
		if len(document) == 0:
			raise PDFProcessingError("This PDF contains no pages.", category="empty_pdf")
		if len(document) > max_pages:
			raise PDFProcessingError(
				"This PDF has too many pages to process safely. Split it into smaller documents.",
				category="context_length",
			)
		pages = tuple(
			PDFPage(page_number=index + 1, text=clean_pdf_text(page.get_text("text")))
			for index, page in enumerate(document)
		)
	finally:
		document.close()
	if not any(page.text for page in pages):
		raise PDFProcessingError(
			"No selectable text was found. This may be a scanned/image-only PDF; OCR is not available yet.",
			category="empty_pdf",
		)
	return PDFDocument(title=material.title, pages=pages)


def chunk_pdf(document, *, chunk_size=None, chunk_overlap=None):
	chunk_size = (
		getattr(settings, "AI_PDF_CHUNK_SIZE", 6000)
		if chunk_size is None else chunk_size
	)
	chunk_overlap = (
		getattr(settings, "AI_PDF_CHUNK_OVERLAP", 500)
		if chunk_overlap is None else chunk_overlap
	)
	if chunk_size <= 0 or chunk_overlap < 0 or chunk_overlap >= chunk_size:
		raise ValueError("chunk_size must be positive and overlap smaller than chunk_size.")
	chunks = []
	for page in document.pages:
		text = page.text.strip()
		start = 0
		while start < len(text):
			end = min(start + chunk_size, len(text))
			if end < len(text):
				boundary = text.rfind(" ", start + chunk_size // 2, end)
				if boundary > start:
					end = boundary
			chunk_text = text[start:end].strip()
			if chunk_text:
				chunks.append(PDFChunk(
					source_title=document.title,
					page_start=page.page_number,
					page_end=page.page_number,
					text=chunk_text,
				))
			if end >= len(text):
				break
			start = max(end - chunk_overlap, start + 1)
	return tuple(chunks)


def extract_authorized_pdf(user, material_id):
	if not getattr(user, "is_authenticated", False) or not getattr(user, "is_active", False):
		from django.core.exceptions import PermissionDenied

		raise PermissionDenied
	from materials.permissions import get_accessible_material

	material = get_accessible_material(user, material_id)
	return extract_pdf_text(material)
