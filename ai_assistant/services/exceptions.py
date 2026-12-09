class AIServiceError(Exception):
	"""A safe, user-facing AI or document processing error."""

	def __init__(self, message, *, category="generation"):
		super().__init__(message)
		self.category = category


class AIConfigurationError(AIServiceError):
	def __init__(self, message):
		super().__init__(message, category="configuration")


class AIProviderError(AIServiceError):
	pass


class PDFProcessingError(AIServiceError):
	pass
