
import logging

from google import genai
from google.genai import types

from .base_provider import BaseAIProvider
from .exceptions import AIConfigurationError, AIProviderError

logger = logging.getLogger(__name__)


class GeminiProvider(BaseAIProvider):
    def __init__(self, configuration):
        if not configuration.gemini_api_key:
            raise AIConfigurationError(
                "GEMINI_API_KEY is not set. Check your .env configuration."
            )

        if not configuration.gemini_model:
            raise AIConfigurationError(
                "GEMINI_MODEL is not set. Configure a supported model."
            )

        self.model = configuration.gemini_model
        self.max_output_tokens = configuration.max_output_tokens
        self.timeout = configuration.timeout

        self.client = genai.Client(
            api_key=configuration.gemini_api_key,
            http_options=types.HttpOptions(
                timeout=int(self.timeout * 1000)
            ),
        )

    def generate_text(
        self,
        prompt,
        *,
        system_instruction=None,
        max_output_tokens=None,
    ):
        if not isinstance(prompt, str) or not prompt.strip():
            raise AIProviderError(
                "The Gemini request cannot be empty.",
                category="invalid_request",
            )

        config_options = {
            "max_output_tokens": (
                max_output_tokens or self.max_output_tokens
            ),
        }

        if system_instruction:
            config_options["system_instruction"] = system_instruction

        try:
            response = self.client.models.generate_content(
                model=self.model,
                contents=prompt.strip(),
                config=types.GenerateContentConfig(**config_options),
            )
        except Exception as error:
            logger.warning(
                "Gemini generation failed: exception_type=%s, status=%s",
                type(error).__name__,
                _get_status(error),
            )
            raise _provider_error(error) from error

        try:
            text = response.text
        except (AttributeError, TypeError) as error:
            raise AIProviderError(
                "Gemini returned an unexpected response format.",
                category="invalid_response",
            ) from error

        if not isinstance(text, str) or not text.strip():
            raise AIProviderError(
                "Gemini returned an empty response.",
                category="invalid_response",
            )

        return text.strip()

    def check_connection(self):
        try:
            self.client.models.get(model=self.model)
        except Exception as error:
            logger.warning(
                "Gemini connection check failed: exception_type=%s, "
                "status=%s",
                type(error).__name__,
                _get_status(error),
            )
            raise _provider_error(error) from error

        return self.get_model_info()

    def get_model_info(self):
        return {
            "provider": "gemini",
            "model": self.model,
            "display_name": self.model,
            "available": True,
        }



def _get_status(error):
    """Extract an HTTP status from a provider exception."""
    for attribute in ("status_code", "status", "code"):
        value = getattr(error, attribute, None)

        if value is None:
            continue

        # Gemini SDK exceptions may expose status as an integer,
        # a string, or an HTTP status enum.
        value = getattr(value, "value", value)

        try:
            return int(value)
        except (TypeError, ValueError):
            continue

    return None


def _provider_error(error):
    """Map provider exceptions to safe, consistent error categories."""
    status = _get_status(error)
    name = type(error).__name__.lower()
    message = str(error).lower()

    if status in (401, 403) or any(
        term in name or term in message
        for term in ("permissiondenied", "unauthenticated", "authentication")
    ):
        category = "authentication"
        safe_message = "Gemini authentication failed. Check your API configuration."

    elif status == 429 or any(
        term in name or term in message
        for term in ("resourceexhausted", "rate limit", "quota")
    ):
        category = "rate_limit"
        safe_message = "Gemini rate limit reached. Please try again later."

    elif status == 404 or "notfound" in name or "not found" in message:
        category = "model"
        safe_message = "Gemini model is unavailable. Check the configured model."

    elif "timeout" in name or "deadline" in message:
        category = "timeout"
        safe_message = "Gemini request timed out. Please try again."

    elif status in (502, 503, 504) or (status is not None and status >= 500):
        category = "provider_unavailable"
        safe_message = "Gemini is temporarily unavailable. Please try again later."

    elif status == 400:
        category = "invalid_request"
        safe_message = "Gemini rejected the request configuration."

    else:
        category = "generation"
        safe_message = "Gemini generation failed. Check the request and try again."

    from .exceptions import AIProviderError
    return AIProviderError(safe_message, category=category)


def _provider_error(error):
    status = _get_status(error)
    name = type(error).__name__.lower()
    message = str(error).lower()

    if (
        status in (401, 403)
        or "permissiondenied" in name
        or "unauthenticated" in name
    ):
        return AIProviderError(
            "Gemini authentication failed. Check the API key and permissions.",
            category="authentication",
        )

    if (
        status == 429
        or "resourceexhausted" in name
        or "rate limit" in message
        or "quota" in message
    ):
        return AIProviderError(
            "Gemini rate limit or quota reached. Try again later.",
            category="rate_limit",
        )

    if status == 404 or "notfound" in name:
        return AIProviderError(
            "The configured Gemini model was not found. Check GEMINI_MODEL.",
            category="model",
        )

    if (
        "timeout" in name
        or "deadline" in name
        or "timeout" in message
    ):
        return AIProviderError(
            "Gemini request timed out. Check the connection or timeout setting.",
            category="timeout",
        )

    if status == 400:
        return AIProviderError(
            "Gemini rejected the request. Check the model and request settings.",
            category="invalid_request",
        )

    if status in (502, 503, 504) or (
        status is not None and status >= 500
    ):
        return AIProviderError(
            "Gemini is temporarily unavailable. Try again later.",
            category="provider_unavailable",
        )

    return AIProviderError(
        "Gemini generation failed. Check the model and request configuration.",
        category="generation",
    )
