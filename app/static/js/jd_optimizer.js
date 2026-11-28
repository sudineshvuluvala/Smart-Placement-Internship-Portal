document.addEventListener("DOMContentLoaded", () => {
    const form = document.getElementById("jd-match-form");
    const statusEl = document.getElementById("jd-match-status");

    if (form) {
        form.addEventListener("submit", async (e) => {
            e.preventDefault();
            const submitBtn = form.querySelector("button[type='submit']");
            submitBtn.disabled = true;
            statusEl.className = "alert alert-info mt-3";
            statusEl.textContent = "Comparing resume with job description...";
            statusEl.classList.remove("d-none");

            try {
                const resp = await fetch("/analysis/jd-match", {
                    method: "POST",
                    headers: {
                        "Content-Type": "application/json",
                        "X-CSRFToken": form.dataset.csrf,
                    },
                    body: JSON.stringify({
                        resume_id: Number(document.getElementById("resume_id").value),
                        role: document.getElementById("role").value,
                        jd_text: document.getElementById("jd_text").value,
                    }),
                });
                const data = await resp.json();
                if (!resp.ok) {
                    statusEl.className = "alert alert-danger mt-3";
                    statusEl.textContent = data.error || "Comparison failed.";
                    submitBtn.disabled = false;
                    return;
                }
                window.location.href = `/jd-optimizer?report_id=${data.report_id}`;
            } catch (err) {
                statusEl.className = "alert alert-danger mt-3";
                statusEl.textContent = "Network error during JD comparison.";
                submitBtn.disabled = false;
            }
        });
    }

    document.querySelectorAll(".suggestion-action-btn").forEach((btn) => {
        btn.addEventListener("click", async () => {
            const sugId = btn.dataset.suggestionId;
            const action = btn.dataset.action;
            const csrf = btn.dataset.csrf;
            const resp = await fetch(`/suggestions/${sugId}/${action}`, {
                method: "POST",
                headers: { "X-CSRFToken": csrf },
            });
            if (resp.ok) {
                window.location.reload();
            }
        });
    });
});
