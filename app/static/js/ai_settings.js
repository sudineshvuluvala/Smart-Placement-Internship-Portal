document.addEventListener("DOMContentLoaded", () => {
    const form = document.getElementById("ai-key-form");
    const testBtn = document.getElementById("test-key-btn");
    const removeBtn = document.getElementById("remove-key-btn");
    const statusBox = document.getElementById("ai-key-status");
    if (!form) return;

    const csrf = form.dataset.csrf;
    const statusBadge = document.getElementById("connection-status-badge");
    const keyInputEl = document.getElementById("personal_api_key");
    const personalRadio = document.getElementById("mode_personal");

    keyInputEl?.addEventListener("input", () => {
        if (keyInputEl.value.trim() && personalRadio) {
            personalRadio.checked = true;
        }
    });

    const showStatus = (cls, msg, badgeText) => {
        statusBox.className = `alert alert-${cls} mt-3`;
        statusBox.textContent = msg;
        statusBox.classList.remove("d-none");
        if (statusBadge && badgeText) {
            statusBadge.textContent = badgeText;
            statusBadge.className = `badge bg-${cls === "success" ? "success" : cls === "danger" ? "danger" : "secondary"}`;
        }
    };

    form.addEventListener("submit", async (e) => {
        e.preventDefault();
        const keyMode = document.querySelector("input[name='key_mode']:checked").value;
        const storageMode = document.querySelector("input[name='storage_mode']:checked").value;
        const apiKey = document.getElementById("personal_api_key").value;

        const resp = await fetch("/settings/ai-key", {
            method: "PUT",
            headers: { "Content-Type": "application/json", "X-CSRFToken": csrf },
            body: JSON.stringify({ key_mode: keyMode, storage_mode: storageMode, api_key: apiKey }),
        });
        const data = await resp.json();
        if (resp.ok) {
            showStatus("success", `Settings saved. Active mode: ${data.key_mode} (${data.storage_mode}).`);
            setTimeout(() => window.location.reload(), 600);
        } else {
            showStatus("danger", data.error || "Unable to save AI key settings.");
        }
    });

    if (testBtn) {
        testBtn.addEventListener("click", async () => {
            const apiKey = document.getElementById("personal_api_key").value;
            showStatus("info", "Testing connection...");
            const resp = await fetch("/settings/ai-key/test", {
                method: "POST",
                headers: { "Content-Type": "application/json", "X-CSRFToken": csrf },
                body: JSON.stringify({ api_key: apiKey }),
            });
            const data = await resp.json();
            showStatus(resp.ok ? "success" : "danger", `${data.status}: ${data.message}`, data.status);
        });
    }

    if (removeBtn) {
        removeBtn.addEventListener("click", async () => {
            const resp = await fetch("/settings/ai-key", {
                method: "DELETE",
                headers: { "X-CSRFToken": csrf },
            });
            if (resp.ok) {
                showStatus("info", "Personal key removed; switched to application mode.");
                setTimeout(() => window.location.reload(), 600);
            }
        });
    }
});
