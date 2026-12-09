document.addEventListener("submit", (event) => {
    const form = event.target.closest("[data-confirm]");
    if (form && !window.confirm(form.dataset.confirm)) {
        event.preventDefault();
        return;
    }

    const loadingForm = event.target.closest("[data-question-paper-form]");
    if (loadingForm) {
        const button = loadingForm.querySelector('button[type="submit"], button:not([type])');
        const status = loadingForm.querySelector(".qp-submit-status");
        if (button) {
            button.disabled = true;
            button.dataset.originalLabel = button.textContent;
            button.textContent = "Working...";
        }
        if (status) status.textContent = "Processing one question at a time. This may take a moment.";
    }
});

document.addEventListener("change", (event) => {
    if (event.target.id !== "course_id") return;
    const subjectSelect = document.getElementById("subject_id");
    const selected = event.target.selectedOptions[0];
    if (!subjectSelect) return;
    subjectSelect.replaceChildren();
    if (!selected || !selected.value) {
        subjectSelect.add(new Option("Select a course first", ""));
        subjectSelect.disabled = true;
        return;
    }
    subjectSelect.add(new Option(selected.dataset.subjectName, selected.dataset.subjectId, true, true));
    subjectSelect.disabled = false;
});

document.addEventListener("click", async (event) => {
    const printButton = event.target.closest("[data-print]");
    if (printButton) {
        window.print();
        return;
    }

    const copyButton = event.target.closest("[data-copy]");
    if (copyButton) {
        try {
            await navigator.clipboard.writeText(copyButton.dataset.copy);
            copyButton.textContent = "Copied";
        } catch {
            copyButton.textContent = "Copy unavailable";
        }
    }
});
