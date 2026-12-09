const yearElement = document.getElementById("current-year");

if (yearElement) {
    yearElement.textContent = new Date().getFullYear();
}

const navigation = document.getElementById("mainNavigation");

if (navigation && window.bootstrap) {
    navigation.querySelectorAll(".nav-link, .nav-register").forEach((link) => {
        link.addEventListener("click", () => {
            if (window.matchMedia("(max-width: 1199.98px)").matches) {
                window.bootstrap.Collapse.getOrCreateInstance(navigation).hide();
            }
        });
    });
}

document.querySelectorAll("form[data-preview-form]").forEach((form) => {
    form.addEventListener("submit", (event) => event.preventDefault());
});

document.querySelectorAll("[data-password-toggle]").forEach((button) => {
    button.addEventListener("click", () => {
        const input = document.getElementById(button.dataset.target);
        if (!input) return;

        const isVisible = input.type === "text";
        input.type = isVisible ? "password" : "text";
        button.setAttribute("aria-label", `${isVisible ? "Show" : "Hide"} ${input.name}`);
        button.querySelector("i").className = `bi ${isVisible ? "bi-eye" : "bi-eye-slash"}`;
    });
});