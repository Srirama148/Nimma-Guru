document.addEventListener("DOMContentLoaded", () => {
    const courseSelect = document.getElementById("quiz-course");
    const materialSelect = document.getElementById("quiz-material");
    if (courseSelect && materialSelect) {
        const materials = Array.from(materialSelect.options).slice(1);
        const updateMaterials = () => {
            const courseId = courseSelect.value;
            materialSelect.replaceChildren(new Option(
                courseId ? "Select a PDF study material" : "Select a course first",
                "",
            ));
            materials.forEach((option) => {
                if (option.dataset.course === courseId) {
                    materialSelect.add(option.cloneNode(true));
                }
            });
            materialSelect.disabled = !courseId;
        };
        courseSelect.addEventListener("change", updateMaterials);
        updateMaterials();
    }

    const generationForm = document.getElementById("ai-quiz-generation-form");
    if (generationForm) {
        generationForm.addEventListener("submit", () => {
            document.getElementById("generate-ai-quiz").disabled = true;
            document.getElementById("quiz-loading").hidden = false;
        });
    }

    const form = document.getElementById("ai-quiz-attempt-form");
    if (form) {
        const cards = Array.from(form.querySelectorAll(".quiz-question"));
        const previous = document.getElementById("quiz-previous");
        const next = document.getElementById("quiz-next");
        const submit = document.getElementById("quiz-submit");
        const position = document.getElementById("quiz-question-position");
        let current = 0;
        const showQuestion = (index) => {
            current = index;
            cards.forEach((card, cardIndex) => {
                card.hidden = cardIndex !== current;
            });
            previous.disabled = current === 0;
            next.hidden = current === cards.length - 1;
            submit.hidden = current !== cards.length - 1;
            position.textContent = `Question ${current + 1} of ${cards.length}`;
        };
        previous.addEventListener("click", () => showQuestion(current - 1));
        next.addEventListener("click", () => showQuestion(current + 1));
        showQuestion(0);
        form.addEventListener("submit", (event) => {
            if (!window.confirm("Submit your quiz now? You cannot change your answers afterward.")) {
                event.preventDefault();
                return;
            }
            submit.disabled = true;
        });
    }

    const chartData = document.getElementById("quiz-result-data");
    const canvas = document.getElementById("quiz-result-chart");
    if (chartData && canvas && window.Chart) {
        const data = JSON.parse(chartData.textContent);
        new window.Chart(canvas, {
            type: "doughnut",
            data: {
                labels: ["Correct", "Incorrect", "Unanswered"],
                datasets: [{
                    data: [data.correct, data.incorrect, data.unanswered],
                    backgroundColor: ["#198754", "#dc3545", "#6c757d"],
                }],
            },
            options: { responsive: true, maintainAspectRatio: false },
        });
    }
});
