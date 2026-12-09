document.addEventListener("DOMContentLoaded", () => {
    const form = document.querySelector("[data-upload-form]");
    if (!form) return;

    const typeSelect = form.querySelector('[name="material_type"]');
    const courseSelect = form.querySelector('[name="course"]');
    const subjectSelect = form.querySelector('[name="subject"]');
    const semesterSelect = form.querySelector('[name="semester"]');
    const courseMetadata = JSON.parse(document.getElementById("material-course-metadata").textContent);
    const pdfField = form.querySelector('[data-field="pdf_file"]');
    const videoField = form.querySelector('[data-field="video_file"]');
    const videoUrlField = form.querySelector('[data-field="video_url"]');
    const pdfInput = pdfField.querySelector('input[type="file"]');
    const videoInput = videoField.querySelector('input[type="file"]');
    const videoUrlInput = videoUrlField.querySelector("input");

    const clearUpload = (input) => {
        input.value = "";
        const checkbox = input.closest(".material-form-field").querySelector('input[type="checkbox"]');
        if (checkbox) checkbox.checked = true;
    };

    const updateMaterialFields = () => {
        const isPdf = typeSelect.value === "pdf";
        pdfField.hidden = !isPdf;
        videoField.hidden = isPdf;
        videoUrlField.hidden = isPdf;
    };
    const updateCourseFields = () => {
        const course = courseMetadata.find((item) => String(item.pk) === courseSelect.value);
        if (course) {
            subjectSelect.value = String(course.subject_id);
            semesterSelect.value = String(course.subject__semester);
        }
    };

    typeSelect.addEventListener("change", () => {
        if (typeSelect.value === "pdf") {
            clearUpload(videoInput);
            videoUrlInput.value = "";
        } else {
            clearUpload(pdfInput);
        }
        updateMaterialFields();
    });
    courseSelect.addEventListener("change", updateCourseFields);
    videoInput.addEventListener("change", () => {
        if (videoInput.files.length) {
            videoUrlInput.value = "";
            const checkbox = videoField.querySelector('input[type="checkbox"]');
            if (checkbox) checkbox.checked = false;
        }
    });
    videoUrlInput.addEventListener("input", () => {
        if (videoUrlInput.value) clearUpload(videoInput);
    });
    pdfInput.addEventListener("change", () => {
        if (pdfInput.files.length) {
            const checkbox = pdfField.querySelector('input[type="checkbox"]');
            if (checkbox) checkbox.checked = false;
        }
    });
    updateMaterialFields();
    updateCourseFields();

    form.addEventListener("submit", (event) => {
        if (form.dataset.submitting === "true") {
            event.preventDefault();
            return;
        }
        event.preventDefault();
        form.dataset.submitting = "true";
        const submitButton = form.querySelector("[data-submit-button]");
        const progress = form.querySelector("[data-upload-progress]");
        const progressBar = form.querySelector("[data-progress-bar]");
        const progressLabel = form.querySelector("[data-progress-label]");
        submitButton.disabled = true;
        progress.hidden = false;

        const request = new XMLHttpRequest();
        request.open("POST", form.action || window.location.href);
        request.setRequestHeader("X-Requested-With", "XMLHttpRequest");
        request.upload.addEventListener("progress", (uploadEvent) => {
            if (!uploadEvent.lengthComputable) return;
            const percentage = Math.round((uploadEvent.loaded / uploadEvent.total) * 100);
            progressBar.value = percentage;
            progressLabel.textContent = `${percentage}%`;
        });
        request.addEventListener("load", () => {
            if (request.responseURL && request.responseURL !== window.location.href) {
                window.location.assign(request.responseURL);
                return;
            }
            document.open();
            document.write(request.responseText);
            document.close();
        });
        request.addEventListener("error", () => {
            form.dataset.submitting = "false";
            submitButton.disabled = false;
            progress.hidden = true;
            window.alert("Upload failed. Check your connection and try again.");
        });
        request.send(new FormData(form));
    });
});