function formatTime(totalSeconds) {
  const hours = Math.floor(totalSeconds / 3600);
  const minutes = Math.floor((totalSeconds % 3600) / 60);
  const seconds = totalSeconds % 60;
  return [hours, minutes, seconds].map((value) => String(value).padStart(2, '0')).join(':');
}

document.addEventListener('DOMContentLoaded', () => {
  const timerDisplay = document.getElementById('countdown-display');
  const timerElement = document.querySelector('.timer-ring');

  if (!timerDisplay || !timerElement) {
    return;
  }

  const expiresAt = new Date(timerElement.dataset.expiresAt).getTime();
  const submitUrl = timerElement.dataset.submitUrl;

  const finishExam = () => {
    timerDisplay.textContent = '00:00:00';

    if (submitUrl) {
      const csrfToken = document.cookie
        .split('; ')
        .find((row) => row.startsWith('csrftoken='))
        ?.split('=')[1];

      fetch(submitUrl, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/x-www-form-urlencoded',
          'X-CSRFToken': csrfToken || '',
          'X-Requested-With': 'XMLHttpRequest',
        },
        body: '_csrf=' + encodeURIComponent(csrfToken || ''),
      }).catch(() => {
        window.location.reload();
      });
    }
  };

  const updateTimer = () => {
    const remainingMs = expiresAt - Date.now();
    const remainingSeconds = Math.max(0, Math.ceil(remainingMs / 1000));

    timerDisplay.textContent = formatTime(remainingSeconds);

    if (remainingMs <= 0) {
      finishExam();
      clearInterval(timerInterval);
    }
  };

  updateTimer();
  const timerInterval = setInterval(updateTimer, 1000);
});
