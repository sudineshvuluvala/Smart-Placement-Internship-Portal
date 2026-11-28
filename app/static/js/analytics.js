document.addEventListener("DOMContentLoaded", () => {
    const raw = document.getElementById("analytics-data");
    if (!raw || typeof Chart === "undefined") return;
    const metrics = JSON.parse(raw.textContent);

    const renderBar = (canvasId, label, obj, color) => {
        const ctx = document.getElementById(canvasId);
        if (!ctx) return;
        new Chart(ctx, {
            type: "bar",
            data: {
                labels: Object.keys(obj),
                datasets: [{ label, data: Object.values(obj), backgroundColor: color }],
            },
            options: { responsive: true, scales: { y: { beginAtZero: true } } },
        });
    };

    renderBar("branchChart", "Applications", metrics.branches || {}, "#0d6efd");
    renderBar("funnelChart", "Count", metrics.funnel || {}, "#198754");
    renderBar("skillsChart", "Missing Count", metrics.top_missing_skills || {}, "#ffc107");
});
