import os

from django.core.management.base import BaseCommand, CommandError

from ai_assistant.services.ai_service import AIService
from ai_assistant.services.configuration import AIConfiguration
from ai_assistant.services.exceptions import AIServiceError


class Command(BaseCommand):
	help = "Check the configured AI provider and run a short generation test."

	def handle(self, *args, **options):
		selected_provider = os.getenv("AI_PROVIDER", "gemini").strip().lower()
		self.stdout.write(f"Selected AI provider: {selected_provider or '(empty)'}")
		try:
			configuration = AIConfiguration.from_environment()
			service = AIService(configuration=configuration)
		except AIServiceError as error:
			self.stdout.write(self.style.ERROR(f"FAIL Configuration: {error}"))
			self._troubleshooting(error.category)
			raise CommandError("AI configuration check failed.") from error

		self.stdout.write(self.style.SUCCESS("PASS Configuration"))
		self.stdout.write(f"Configured model: {configuration.model}")
		try:
			model_info = service.check_connection()
		except AIServiceError as error:
			label = _diagnostic_stage(error.category)
			self.stdout.write(self.style.ERROR(f"FAIL {label}: {error}"))
			self._troubleshooting(error.category)
			raise CommandError(f"AI {label.lower()} check failed.") from error
		self.stdout.write(self.style.SUCCESS("PASS Provider connection"))
		self.stdout.write(f"Model available: {model_info.get('display_name', configuration.model)}")

		try:
			response = service.generate_text(
				"Reply with a short confirmation that the AI connection works.",
				system_instruction="This is a brief provider connectivity test.",
				max_output_tokens=64,
			)
			if not response.strip():
				raise AIServiceError(
					"The provider returned an empty response.",
					category="invalid_response",
				)
		except AIServiceError as error:
			self.stdout.write(
				self.style.ERROR(f"FAIL Generation: {error}")
			)
			self._troubleshooting(error.category)
			raise CommandError("AI generation check failed.") from error

		self.stdout.write(self.style.SUCCESS("PASS Generation test"))
		self.stdout.write("AI provider diagnostics completed successfully.")

	def _troubleshooting(self, category):
		suggestions = {
			"configuration": "Review the selected provider's required .env settings.",
			"authentication": "Check the provider credentials and required API permissions.",
			"model": "Verify the configured model identifier; for LM Studio, load that model in its local server.",
			"connection": "Start the LM Studio local API server or check internet access for Gemini.",
			"provider_unavailable": "Check provider service status and try again later.",
			"timeout": "Check connectivity or increase AI_REQUEST_TIMEOUT.",
			"rate_limit": "Wait before retrying or check provider rate limits.",
		}
		self.stdout.write(f"Troubleshooting: {suggestions.get(category, 'Check provider configuration and try again.')}")


def _diagnostic_stage(category):
	if category == "authentication":
		return "Authentication"
	if category == "model":
		return "Model availability"
	if category in {"connection", "provider_unavailable", "timeout"}:
		return "Connection"
	return "Connection"
