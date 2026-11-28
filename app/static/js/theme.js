document.addEventListener("DOMContentLoaded", () => {
    // Clean up any dark-mode preference saved by earlier versions.
    try { localStorage.removeItem("portal_theme"); } catch (e) {}
    document.documentElement.removeAttribute("data-theme");

    const sidebarToggle = document.getElementById("sidebar-toggle-btn");
    const sidebar = document.getElementById("app-sidebar");
    if (sidebarToggle && sidebar) {
        const backdrop = document.createElement("div");
        backdrop.className = "sidebar-backdrop";
        document.body.appendChild(backdrop);
        const setOpen = (open) => {
            sidebar.classList.toggle("open", open);
            backdrop.classList.toggle("show", open);
            sidebarToggle.setAttribute("aria-expanded", open ? "true" : "false");
            document.body.classList.toggle("no-scroll", open);
        };
        sidebarToggle.addEventListener("click", () => setOpen(!sidebar.classList.contains("open")));
        backdrop.addEventListener("click", () => setOpen(false));
        sidebar.querySelectorAll("a").forEach((a) => a.addEventListener("click", () => setOpen(false)));
        window.addEventListener("resize", () => { if (window.innerWidth >= 992) setOpen(false); });
        document.addEventListener("keydown", (e) => { if (e.key === "Escape") setOpen(false); });
    }

    if ("serviceWorker" in navigator) {
        navigator.serviceWorker.register("/static/sw.js").catch(() => {});
    }

    const roleSelect = document.getElementById("role");
    const recBox = document.getElementById("recruiter-fields-box");
    if (roleSelect && recBox) {
        const syncRoleFields = () => {
            recBox.classList.toggle("d-none", roleSelect.value !== "recruiter");
        };
        roleSelect.addEventListener("change", syncRoleFields);
        syncRoleFields();
    }
});
