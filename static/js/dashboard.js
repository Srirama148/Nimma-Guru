(() => {
    const palette = ["#0B3D91", "#16A085", "#74A9E8", "#F0B44D", "#D97762"];

    function readChartData(elementId) {
        const element = document.getElementById(elementId);
        return element ? JSON.parse(element.textContent) : [];
    }

    function drawChart(canvas, data, kind, chartType) {
        if (!canvas || !data.length || !window.Chart) return;
        const resolvedType = chartType || (kind.includes("completion") || kind.includes("distribution") || kind.includes("passfail") || kind.includes("category") ? "doughnut" : kind.includes("trend") || kind.includes("activity") ? "line" : "bar");
        const isDoughnut = resolvedType === "doughnut";
        const isLine = resolvedType === "line";
        new Chart(canvas, {
            type: resolvedType,
            data: {
                labels: data.map((item) => item.label),
                datasets: [{
                    label: isLine ? "Trend" : kind.startsWith("teacher-") ? "Enrollment" : "Records",
                    data: data.map((item) => item.value),
                    backgroundColor: isDoughnut ? palette : "rgba(11, 61, 145, 0.78)",
                    borderColor: isLine ? "#16A085" : "#0B3D91",
                    borderWidth: isLine ? 2 : 0,
                    borderRadius: isLine ? 0 : 4,
                    fill: false,
                    tension: 0.3,
                }],
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                plugins: { legend: { display: isDoughnut || isLine, position: "bottom" } },
                scales: isDoughnut ? {} : { y: { beginAtZero: true, ticks: { precision: 0 } } },
            },
        });
    }

    document.querySelectorAll("canvas[data-chart]").forEach((canvas) => {
        const kind = canvas.dataset.chart;
        const chartType = canvas.dataset.type || "bar";
        const dataId = canvas.dataset.dataId || `${kind}-data`;
        drawChart(canvas, readChartData(dataId), kind, chartType);
    });
})();