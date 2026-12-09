import re
from urllib.parse import parse_qs, urlparse

import pymupdf as fitz
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import URLValidator


YOUTUBE_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be"}


def validate_pdf_file(uploaded_file):
	limit_mb = settings.MATERIAL_PDF_MAX_SIZE // (1024 * 1024)
	stored_file = getattr(uploaded_file, "_committed", False)
	stream = uploaded_file.storage.open(uploaded_file.name, "rb") if stored_file else uploaded_file
	if not uploaded_file.name.lower().endswith(".pdf"):
		raise ValidationError("Upload a PDF file.")
	if uploaded_file.size > settings.MATERIAL_PDF_MAX_SIZE:
		raise ValidationError(f"PDF files must be {limit_mb} MB or smaller.")
	try:
		stream.seek(0)
		content = stream.read()
		with fitz.open(stream=content, filetype="pdf") as document:
			if document.is_encrypted or document.page_count < 1:
				raise ValidationError("PDF must be readable, unencrypted and contain at least one page.")
	except (fitz.FileDataError, fitz.EmptyFileError, RuntimeError, ValueError) as error:
		raise ValidationError("The uploaded file is not a valid PDF document.") from error
	finally:
		if stored_file:
			stream.close()
		else:
			uploaded_file.seek(0)


def validate_video_file(uploaded_file):
	limit_mb = settings.MATERIAL_VIDEO_MAX_SIZE // (1024 * 1024)
	stored_file = getattr(uploaded_file, "_committed", False)
	stream = uploaded_file.storage.open(uploaded_file.name, "rb") if stored_file else uploaded_file
	if not uploaded_file.name.lower().endswith(".mp4"):
		raise ValidationError("Upload an MP4 video file.")
	if uploaded_file.size > settings.MATERIAL_VIDEO_MAX_SIZE:
		raise ValidationError(f"MP4 video files must be {limit_mb} MB or smaller.")
	try:
		stream.seek(0)
		position = 0
		boxes = set()
		while position < uploaded_file.size:
			if uploaded_file.size - position < 8:
				raise ValidationError("The uploaded file is not a complete MP4 container.")
			header = stream.read(8)
			box_size = int.from_bytes(header[:4], "big")
			box_type = header[4:8]
			header_size = 8
			if box_size == 1:
				extended_size = stream.read(8)
				if len(extended_size) != 8:
					raise ValidationError("The uploaded file is not a complete MP4 container.")
				box_size = int.from_bytes(extended_size, "big")
				header_size = 16
			elif box_size == 0:
				box_size = uploaded_file.size - position
			if box_size < header_size or position + box_size > uploaded_file.size:
				raise ValidationError("The uploaded file is not a complete MP4 container.")
			if box_type == b"ftyp":
				if position != 0 or box_size < 16:
					raise ValidationError("The uploaded file is not a valid MP4 video.")
				brand = stream.read(4)
				if not brand.isalnum():
					raise ValidationError("The uploaded file is not a valid MP4 video.")
				boxes.add("ftyp")
			elif box_type == b"moov":
				boxes.add("moov")
			elif box_type == b"mdat" and box_size > header_size:
				boxes.add("mdat")
			position += box_size
			stream.seek(position)
	finally:
		if stored_file:
			stream.close()
		else:
			uploaded_file.seek(0)
	if not {"ftyp", "moov", "mdat"}.issubset(boxes):
		raise ValidationError("The uploaded file is not a valid MP4 video.")


def youtube_embed_url(value):
	try:
		parsed = urlparse(value)
		if (
			parsed.scheme != "https"
			or parsed.hostname not in YOUTUBE_HOSTS
			or parsed.username
			or parsed.password
			or parsed.port not in (None, 443)
		):
			return ""
		if parsed.hostname == "youtu.be":
			video_id = parsed.path.strip("/").split("/")[0]
		elif parsed.path == "/watch":
			video_id = parse_qs(parsed.query).get("v", [""])[0]
		elif parsed.path.startswith(("/embed/", "/shorts/")):
			video_id = parsed.path.split("/")[2]
		else:
			return ""
		if not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
			return ""
		return f"https://www.youtube-nocookie.com/embed/{video_id}"
	except (AttributeError, IndexError, ValueError):
		return ""


def validate_video_url(value):
	if not value:
		return
	URLValidator(schemes=("https",))(value)
	if not youtube_embed_url(value):
		raise ValidationError("Use a valid HTTPS YouTube video URL.")