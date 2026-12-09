import ipaddress
import os
from dataclasses import dataclass
from urllib.parse import urlsplit

from .exceptions import AIConfigurationError


@dataclass(frozen=True)
class AIConfiguration:
	provider: str
	gemini_api_key: str
	gemini_model: str
	lm_studio_base_url: str
	lm_studio_model: str
	timeout: float
	max_output_tokens: int
	pdf_chunk_size: int
	pdf_chunk_overlap: int

	@property
	def model(self):
		return self.gemini_model if self.provider == "gemini" else self.lm_studio_model

	@classmethod
	def from_environment(cls):
		provider = os.getenv("AI_PROVIDER", "gemini").strip().lower()
		if provider not in {"gemini", "lmstudio"}:
			raise AIConfigurationError(
				"AI_PROVIDER must be either 'gemini' or 'lmstudio'."
			)

		try:
			timeout = float(os.getenv("AI_REQUEST_TIMEOUT", "120"))
			max_output_tokens = int(os.getenv("AI_MAX_OUTPUT_TOKENS", "2048"))
			chunk_size = int(os.getenv("AI_PDF_CHUNK_SIZE", "6000"))
			chunk_overlap = int(os.getenv("AI_PDF_CHUNK_OVERLAP", "500"))
		except ValueError as error:
			raise AIConfigurationError(
				"AI timeout, output token, and PDF chunk settings must be valid numbers."
			) from error
		if timeout <= 0 or max_output_tokens <= 0 or chunk_size <= 0:
			raise AIConfigurationError(
				"AI timeout, output token, and PDF chunk size settings must be positive."
			)
		if chunk_overlap < 0 or chunk_overlap >= chunk_size:
			raise AIConfigurationError(
				"AI_PDF_CHUNK_OVERLAP must be zero or less than AI_PDF_CHUNK_SIZE."
			)

		base_url = os.getenv(
			"LM_STUDIO_BASE_URL", "http://127.0.0.1:1234/v1",
		).strip().rstrip("/")
		if provider == "lmstudio":
			_validate_local_url(base_url)

		configuration = cls(
			provider=provider,
			gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
			gemini_model=os.getenv("GEMINI_MODEL", "").strip(),
			lm_studio_base_url=base_url,
			lm_studio_model=os.getenv("LM_STUDIO_MODEL", "").strip(),
			timeout=timeout,
			max_output_tokens=max_output_tokens,
			pdf_chunk_size=chunk_size,
			pdf_chunk_overlap=chunk_overlap,
		)
		if provider == "gemini":
			if not configuration.gemini_api_key:
				raise AIConfigurationError(
					"GEMINI_API_KEY is not set. Add the key to the project .env file."
				)
			if not configuration.gemini_model:
				raise AIConfigurationError(
					"GEMINI_MODEL is not set. Configure a currently supported model identifier."
				)
		elif not configuration.lm_studio_model:
			raise AIConfigurationError(
				"LM_STUDIO_MODEL is not set. Configure the identifier shown by LM Studio."
			)
		return configuration


def _validate_local_url(base_url):
	try:
		parsed = urlsplit(base_url)
		hostname = parsed.hostname
		local_host = hostname == "localhost" or (
			hostname is not None and ipaddress.ip_address(hostname).is_loopback
		)
	except ValueError:
		local_host = False
		parsed = None
	if (
		parsed is None
		or parsed.scheme not in {"http", "https"}
		or not local_host
		or not parsed.netloc
		or parsed.username
		or parsed.password
		or parsed.query
		or parsed.fragment
	):
		raise AIConfigurationError(
			"LM_STUDIO_BASE_URL must point to a local LM Studio server such as "
			"http://127.0.0.1:1234/v1. Do not expose it publicly."
		)
