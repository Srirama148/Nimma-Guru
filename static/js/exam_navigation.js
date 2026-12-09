document.addEventListener('DOMContentLoaded', () => {
  const answerForm = document.querySelector('form[data-save-on-change="true"]');
  if (!answerForm) {
    return;
  }

  const radioInputs = answerForm.querySelectorAll('input[type="radio"], textarea, input[type="checkbox"]');
  radioInputs.forEach((element) => {
    element.addEventListener('change', () => {
      if (element.name === 'selected_answer' || element.name === 'bookmark' || element.name === 'answer_text') {
        answerForm.requestSubmit();
      }
    });
  });

  const clearButton = document.querySelector('.clear-answer-btn');
  if (clearButton) {
    clearButton.addEventListener('click', () => {
      const form = clearButton.closest('form');
      if (!form) {
        return;
      }

      form.querySelectorAll('input[name="selected_answer"]').forEach((input) => {
        input.checked = false;
      });

      const answerInput = form.querySelector('textarea[name="answer_text"]');
      if (answerInput) {
        answerInput.value = '';
      }

      form.requestSubmit();
    });
  }
});
