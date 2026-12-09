from abc import ABC, abstractmethod


class BaseAIProvider(ABC):
	@abstractmethod
	def generate_text(self, prompt, *, system_instruction=None, max_output_tokens=None):
		raise NotImplementedError

	@abstractmethod
	def check_connection(self):
		raise NotImplementedError

	@abstractmethod
	def get_model_info(self):
		raise NotImplementedError
