import os
import re
from pathlib import PurePosixPath

from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.utils.deconstruct import deconstructible


def is_safe_material_name(name, folder, suffix):
	path = PurePosixPath(name)
	return (
		not path.is_absolute()
		and "\\" not in name
		and len(path.parts) == 3
		and path.parts[:2] == ("materials", folder)
		and re.fullmatch(rf"[0-9a-f]{{32}}\.{suffix}", path.name) is not None
	)


@deconstructible
class PrivateMaterialStorage(FileSystemStorage):
	def __init__(self):
		super().__init__(location=settings.PRIVATE_MEDIA_ROOT, base_url=None)

	@property
	def location(self):
		return os.path.abspath(settings.PRIVATE_MEDIA_ROOT)

	@property
	def base_url(self):
		return None