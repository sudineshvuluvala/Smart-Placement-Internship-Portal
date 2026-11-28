document.addEventListener("DOMContentLoaded", () => {
    document.querySelectorAll(".confirm-skill-btn").forEach((btn) => {
        btn.addEventListener("click", async () => {
            btn.disabled = true;
            const resp = await fetch(`/skill-gap/${btn.dataset.reportId}/confirm-skill`, {
                method: "POST",
                headers: {
                    "Content-Type": "application/json",
                    "X-CSRFToken": btn.dataset.csrf,
                },
                body: JSON.stringify({ skill_id: Number(btn.dataset.skillId) }),
            });
            if (resp.ok) {
                window.location.reload();
            } else {
                btn.disabled = false;
            }
        });
    });

    document.querySelectorAll(".progress-select").forEach((sel) => {
        sel.addEventListener("change", async () => {
            await fetch(`/learning-progress/${sel.dataset.resourceId}`, {
                method: "POST",
                headers: {
                    "Content-Type": "application/json",
                    "X-CSRFToken": sel.dataset.csrf,
                },
                body: JSON.stringify({ status: sel.value }),
            });
        });
    });
});
