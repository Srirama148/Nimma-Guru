document.addEventListener("DOMContentLoaded", () => {
	const courseSelect = document.getElementById("notes-course");
	const materialSelect = document.getElementById("notes-material");
	if (courseSelect && materialSelect) {
		const options = Array.from(materialSelect.querySelectorAll("option[data-course]"));
		courseSelect.addEventListener("change", () => {
			const courseId = courseSelect.value;
			options.forEach((option) => {
				option.hidden = option.dataset.course !== courseId;
			});
			materialSelect.value = "";
			materialSelect.disabled = !courseId;
			materialSelect.options[0].textContent = courseId
				? "Select a PDF study material"
				: "Select a course first";
		});
	}

	const form = document.getElementById("notes-generation-form");
	if (form) {
		form.addEventListener("submit", () => {
			const button = document.getElementById("generate-notes-button");
			const loading = document.getElementById("notes-loading");
			button.disabled = true;
			loading.hidden = false;
		});
	}

	const copyButton = document.getElementById("copy-notes");
	const noteContent = document.getElementById("generated-note-content");
	if (copyButton && noteContent) {
		copyButton.addEventListener("click", async () => {
			try {
				await navigator.clipboard.writeText(noteContent.innerText);
				copyButton.innerHTML = '<i class="bi bi-check2 me-1"></i>Copied';
			} catch {
				copyButton.textContent = "Copy unavailable";
			}
		});
	}
});
