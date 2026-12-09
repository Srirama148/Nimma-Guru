from openai import (
	APIConnectionError,
	APITimeoutError,
	AuthenticationError,
	BadRequestError,
	NotFoundError,
	OpenAI,
	OpenAIError,
	RateLimitError,
)

from .base_provider import BaseAIProvider
from .exceptions import AIConfigurationError, AIProviderError


class LMStudioProvider(BaseAIProvider):
	def __init__(self, configuration):
		if not configuration.lm_studio_model:
			raise AIConfigurationError(
				"LM_STUDIO_MODEL is not set. Configure the identifier shown by LM Studio."
			)
		self.model = configuration.lm_studio_model
		self.max_output_tokens = configuration.max_output_tokens
		self.client = OpenAI(
			base_url=configuration.lm_studio_base_url,
			api_key="lm-studio",
			timeout=configuration.timeout,
			max_retries=0,
		)

	def generate_text(self, prompt, *, system_instruction=None, max_output_tokens=None):
		messages = []
		if system_instruction:
			messages.append({"role": "system", "content": system_instruction})
		messages.append({"role": "user", "content": prompt})
		try:
			response = self.client.chat.completions.create(
				model=self.model,
				messages=messages,
				max_tokens=max_output_tokens or self.max_output_tokens,
			)
		except OpenAIError as error:
			raise _provider_error(error) from error
		try:
			text = response.choices[0].message.content
		except (AttributeError, IndexError, TypeError) as error:
			raise AIProviderError(
				"LM Studio returned a response in an unexpected format.",
				category="invalid_response",
			) from error
		if not isinstance(text, str) or not text.strip():
			raise AIProviderError(
				"LM Studio returned an empty response.",
				category="invalid_response",
			)
		return text.strip()

	def check_connection(self):
		models = self.client.models.list()
		available = {item.id for item in models.data if getattr(item, "id", None)}
		if self.model not in available:
			raise AIProviderError(
				"The configured model is not loaded in LM Studio. Load it in LM Studio "
				"and set LM_STUDIO_MODEL to the exact model identifier.",
				category="model",
			)
		return self.get_model_info()

	def get_model_info(self):
		return {
			"provider": "lmstudio",
			"model": self.model,
			"display_name": self.model,
			"available": True,
		}


def _provider_error(error):
	if isinstance(error, APITimeoutError):
		return AIProviderError(
			"LM Studio request timed out. Check the loaded model or increase AI_REQUEST_TIMEOUT.",
			category="timeout",
		)
	if isinstance(error, APIConnectionError):
		return AIProviderError(
			"Could not connect to LM Studio. Start its local API server and check "
			"LM_STUDIO_BASE_URL.",
			category="connection",
		)
	if isinstance(error, AuthenticationError):
		return AIProviderError(
			"LM Studio rejected the request. Check whether its local API server requires authentication.",
			category="authentication",
		)
	if isinstance(error, RateLimitError):
		return AIProviderError(
			"LM Studio is busy or rate-limited. Wait and try again.",
			category="rate_limit",
		)
	if isinstance(error, NotFoundError):
		return AIProviderError(
			"LM Studio could not find the configured model. Load it and verify LM_STUDIO_MODEL.",
			category="model",
		)
	if isinstance(error, BadRequestError):
		return AIProviderError(
			"LM Studio rejected the request. Check that the configured model is loaded "
			"and supports chat completions.",
			category="model",
		)
	return AIProviderError(
		"LM Studio could not complete the request. Check that its local API server is running.",
		category="generation",
	)
