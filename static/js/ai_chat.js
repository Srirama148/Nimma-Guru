document.addEventListener("DOMContentLoaded", () => {
    const form = document.querySelector("[data-chat-form]");
    const input = document.querySelector("[data-chat-input]");
    const sendButton = document.querySelector("[data-send-button]");
    const typingIndicator = document.querySelector("[data-typing-indicator]");

    if (input) {
        const resizeInput = () => {
            input.style.height = "auto";
            input.style.height = `${Math.min(input.scrollHeight, 180)}px`;
        };
        input.addEventListener("input", resizeInput);
        input.addEventListener("keydown", (event) => {
            if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
                event.preventDefault();
                if (form && form.requestSubmit) form.requestSubmit();
            }
        });
    }

    if (form) {
        form.addEventListener("submit", () => {
            if (sendButton) {
                sendButton.disabled = true;
                sendButton.querySelector("span").textContent = "Sending…";
            }
            if (typingIndicator) typingIndicator.hidden = false;
        });
    }

    const sidebar = document.querySelector("[data-chat-sidebar]");
    const backdrop = document.querySelector(".ai-sidebar-backdrop");
    const toggles = document.querySelectorAll("[data-sidebar-toggle]");
    const closes = document.querySelectorAll("[data-sidebar-close]");
    const setSidebarOpen = (open) => {
        if (!sidebar || !backdrop) return;
        sidebar.classList.toggle("is-open", open);
        backdrop.classList.toggle("is-open", open);
        toggles.forEach((button) => button.setAttribute("aria-expanded", String(open)));
    };
    toggles.forEach((button) => button.addEventListener("click", () => setSidebarOpen(true)));
    closes.forEach((button) => button.addEventListener("click", () => setSidebarOpen(false)));

    document.querySelectorAll("[data-confirm]").forEach((button) => {
        button.addEventListener("click", (event) => {
            if (!window.confirm(button.dataset.confirm)) event.preventDefault();
        });
    });

    const transcript = document.getElementById("chat-transcript");
    if (transcript) transcript.scrollTop = transcript.scrollHeight;
});