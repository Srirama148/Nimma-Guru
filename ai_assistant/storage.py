import os

from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.utils.deconstruct import deconstructible


@deconstructible
class PrivateQuestionPaperStorage(FileSystemStorage):
	def __init__(self):
		super().__init__(location=settings.PRIVATE_MEDIA_ROOT, base_url=None)

	@property
	def location(self):
		return os.path.abspath(settings.PRIVATE_MEDIA_ROOT)

	@property
	def base_url(self):
		return None
