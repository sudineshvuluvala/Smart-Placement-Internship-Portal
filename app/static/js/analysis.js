document.addEventListener("DOMContentLoaded", () => {
    const btn = document.getElementById("run-analysis-btn");
    if (!btn) return;

    const statusBox = document.getElementById("analysis-status");
    const csrfToken = btn.dataset.csrf;
    const resumeId = btn.dataset.resumeId;

    btn.addEventListener("click", async () => {
        btn.disabled = true;
        statusBox.className = "alert alert-info mt-3";
        statusBox.textContent = "Queuing AI resume analysis...";
        statusBox.classList.remove("d-none");

        try {
            const resp = await fetch("/analysis/resume", {
                method: "POST",
                headers: {
                    "Content-Type": "application/json",
                    "X-CSRFToken": csrfToken,
                },
                body: JSON.stringify({ resume_id: Number(resumeId) }),
            });
            const data = await resp.json();
            if (!resp.ok) {
                statusBox.className = "alert alert-warning mt-3";
                statusBox.textContent = data.error || "Unable to start analysis.";
                btn.disabled = false;
                return;
            }

            const jobId = data.job_id;
            const poll = async () => {
                const stResp = await fetch(`/jobs/status/${encodeURIComponent(jobId)}`);
                const stData = await stResp.json();
                if (stData.status === "finished") {
                    if (stData.result && stData.result.error) {
                        statusBox.className = "alert alert-danger mt-3";
                        statusBox.textContent = `${stData.result.status}: ${stData.result.error}`;
                        btn.disabled = false;
                    } else {
                        window.location.reload();
                    }
                } else if (stData.status === "failed") {
                    statusBox.className = "alert alert-danger mt-3";
                    statusBox.textContent = "Analysis job failed. Please retry.";
                    btn.disabled = false;
                } else {
                    statusBox.textContent = `Job status: ${stData.status}...`;
                    setTimeout(poll, 1500);
                }
            };
            poll();
        } catch (err) {
            statusBox.className = "alert alert-danger mt-3";
            statusBox.textContent = "Network error while contacting server.";
            btn.disabled = false;
        }
    });
});
