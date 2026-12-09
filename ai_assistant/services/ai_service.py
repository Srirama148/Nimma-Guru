import json
import re

from .configuration import AIConfiguration
from .exceptions import AIConfigurationError, AIServiceError
from .gemini_provider import GeminiProvider
from .lmstudio_provider import LMStudioProvider
from .prompt_templates import (
	answer_prompt,
	notes_prompt,
	question_answer_prompt,
	quiz_prompt,
)


class AIService:
	def __init__(self, configuration=None, provider=None):
		self.configuration = configuration or AIConfiguration.from_environment()
		if provider is not None:
			self.provider = provider
		elif self.configuration.provider == "gemini":
			self.provider = GeminiProvider(self.configuration)
		elif self.configuration.provider == "lmstudio":
			self.provider = LMStudioProvider(self.configuration)
		else:
			raise AIConfigurationError("AI_PROVIDER must be either 'gemini' or 'lmstudio'.")

	def generate_text(self, prompt, *, system_instruction=None, max_output_tokens=None):
		if not isinstance(prompt, str) or not prompt.strip():
			raise AIServiceError("The AI request cannot be empty.", category="invalid_request")
		if max_output_tokens is not None and (
			not isinstance(max_output_tokens, int) or max_output_tokens <= 0
		):
			raise AIServiceError(
				"AI output token limit must be a positive integer.",
				category="invalid_request",
			)
		result = self.provider.generate_text(
			prompt.strip(),
			system_instruction=system_instruction,
			max_output_tokens=max_output_tokens,
		)
		if not isinstance(result, str) or not result.strip():
			raise AIServiceError(
				"The selected AI model returned an empty response.",
				category="invalid_response",
			)
		return result.strip()

	def check_connection(self):
		return self.provider.check_connection()

	def get_model_info(self):
		return self.provider.get_model_info()

	def generate_answer(self, question, context):
		prompt = answer_prompt(question, context)
		return self.generate_text(
			prompt.user_prompt, system_instruction=prompt.system_instruction,
		)

	def generate_notes(self, context):
		prompt = notes_prompt(context)
		return self.generate_text(
			prompt.user_prompt, system_instruction=prompt.system_instruction,
		)

	def generate_quiz(self, context, number_of_questions):
		prompt = quiz_prompt(context, number_of_questions)
		result = self.generate_text(
			prompt.user_prompt, system_instruction=prompt.system_instruction,
		)
		json_result = re.sub(
			r"^\s*```(?:json)?\s*|\s*```\s*$", "", result, flags=re.IGNORECASE,
		)
		try:
			quiz = json.loads(json_result)
		except json.JSONDecodeError as error:
			raise AIServiceError(
				"The AI response was not valid quiz data. Try again.",
				category="invalid_response",
			) from error
		if not _valid_quiz(quiz, number_of_questions):
			raise AIServiceError(
				"The AI response did not match the required quiz format. Try again.",
				category="invalid_response",
			)
		return quiz

	def generate_question_answer(self, question, context):
		prompt = question_answer_prompt(question, context)
		return self.generate_text(
			prompt.user_prompt, system_instruction=prompt.system_instruction,
		)


def _valid_quiz(quiz, expected_count):
	if not isinstance(quiz, dict) or not isinstance(quiz.get("questions"), list):
		return False
	if len(quiz["questions"]) != expected_count:
		return False
	for question in quiz["questions"]:
		if not isinstance(question, dict):
			return False
		if not all(isinstance(question.get(key), str) and question[key].strip()
			for key in ("question", "correct_answer", "explanation")):
			return False
		options = question.get("options")
		if (
			not isinstance(options, list)
			or len(options) != 4
			or not all(isinstance(option, str) and option.strip() for option in options)
			or question["correct_answer"] not in options
		):
			return False
	return True


def get_ai_service():
	return AIService()
