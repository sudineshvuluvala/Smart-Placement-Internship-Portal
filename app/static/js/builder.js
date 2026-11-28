document.addEventListener("DOMContentLoaded", () => {
    const fields = [
        "title",
        "full_name",
        "email",
        "phone",
        "links",
        "summary",
        "education",
        "skills",
        "experience",
        "projects",
        "certificates",
    ];
    const templateSelect = document.getElementById("template_name");
    const previewBox = document.getElementById("resume-live-preview");
    const mainForm = document.getElementById("builder-main-form");
    if (!previewBox) return;

    const escapeHtml = (str) =>
        (str || "")
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;");

    const normalizeRawLines = (rawText, isProjectOrExp = false) => {
        const rawLines = (rawText || "").split("\n");
        const merged = [];
        for (const raw of rawLines) {
            const line = raw.replace(/\s+/g, " ").trim();
            if (!line) continue;
            const isBullet = /^[•\-*▪◦]/.test(line);
            if (isBullet) {
                merged.push("• " + line.replace(/^[•\-*▪◦]\s*/, ""));
                continue;
            }
            if (merged.length > 0) {
                const prev = merged[merged.length - 1];
                const prevIsBullet = prev.startsWith("• ");
                const startsLower = /^[a-z0-9(]/.test(line);
                const prevIncomplete =
                    !/[.!?:]$/.test(prev) &&
                    (/(?:,|;|-|\band|\bor|\bwith|\busing|\bfor|\bto|\bin|\bon|\bof|\bby|\bas|\ba|\ban|\bthe)$/i.test(prev) ||
                        prev.length >= 58 ||
                        startsLower);
                if (!isProjectOrExp) {
                    merged[merged.length - 1] = `${prev} ${line}`;
                    continue;
                }
                if ((prevIsBullet && (startsLower || prevIncomplete)) || (!prevIsBullet && startsLower && prevIncomplete)) {
                    merged[merged.length - 1] = `${prev} ${line}`;
                    continue;
                }
            }
            merged.push(line);
        }
        return merged;
    };

    const formatBlockLines = (rawText, isProjectOrExp = false) => {
        const lines = normalizeRawLines(rawText, isProjectOrExp);
        return lines
            .map((line) => {
                if (!line) return "";
                if (/^[•\-*]/.test(line)) {
                    const cleaned = line.replace(/^[•\-*]\s*/, "");
                    return `<div class="pdf-bullet-line">&bull; ${escapeHtml(cleaned)}</div>`;
                }
                if (isProjectOrExp && line.length < 95 && !line.endsWith(".")) {
                    return `<div class="pdf-subhead-line">${escapeHtml(line)}</div>`;
                }
                return `<div class="pdf-body-line">${escapeHtml(line)}</div>`;
            })
            .join("");
    };

    const formatSkillsBlock = (rawSkills, isDarkSidebar = false) => {
        const raw = (rawSkills || "").trim();
        if (!raw) {
            return isDarkSidebar
                ? `<span class="text-white-50 small">Click to add skills...</span>`
                : `<span class="text-muted small">Click here to add skills (comma-separated)...</span>`;
        }
        // Split inline category headers like "Cybersecurity: A, B Languages: Python, C"
        const normalized = raw.replace(/\s+(?=[A-Z][A-Za-z0-9/&+\-\s]{1,22}:\s)/g, "\n");
        const lines = normalized.split("\n").map((l) => l.trim()).filter(Boolean);
        const hasCategories = lines.some((l) => /^[A-Za-z0-9/&+\-\s]{2,25}:\s*\S/.test(l));

        if (hasCategories && !isDarkSidebar) {
            return lines
                .map((ln) => {
                    const idx = ln.indexOf(":");
                    if (idx > 0 && idx < 28) {
                        const cat = ln.slice(0, idx).trim();
                        const items = ln
                            .slice(idx + 1)
                            .split(",")
                            .map((s) => s.trim())
                            .filter(Boolean);
                        return `<div class="pdf-body-line mb-1"><strong style="color:#0f172a;">${escapeHtml(cat)}:</strong> ${items.map(escapeHtml).join(", ")}</div>`;
                    }
                    return `<div class="pdf-body-line mb-1">${escapeHtml(ln)}</div>`;
                })
                .join("");
        }

        const skillList = normalized
            .split(/[,|\n]+/)
            .map((s) => s.replace(/^[A-Za-z0-9/&+\-\s]{2,22}:\s*/, "").trim())
            .filter(Boolean);

        if (isDarkSidebar) {
            return skillList
                .map(
                    (s) =>
                        `<span style="display:inline-block;background:rgba(56,189,248,0.14);border:1px solid rgba(56,189,248,0.35);color:#e0f2fe;border-radius:4px;padding:2px 7px;font-size:0.73rem;margin:0 4px 5px 0;">${escapeHtml(s)}</span>`
                )
                .join("");
        }
        return skillList.map((s) => `<span class="pdf-skill-pill">${escapeHtml(s)}</span>`).join("");
    };

    const htmlToPlainLines = (el) => {
        const clone = el.cloneNode(true);
        clone.querySelectorAll("div, p, li, br").forEach((node) => {
            if (node.tagName === "BR") {
                node.replaceWith("\n");
            } else {
                node.prepend(document.createTextNode("\n"));
            }
        });
        return (clone.textContent || "")
            .split("\n")
            .map((ln) => ln.trim())
            .filter(Boolean)
            .join("\n");
    };

    const updatePreview = () => {
        const val = (id) => (document.getElementById(id)?.value || "").trim();
        const tmpl = templateSelect ? templateSelect.value : "modern_sidebar";
        const accentMap = {
            classic: "#0f172a",
            modern_sidebar: "#2563eb",
            modern_clean: "#2563eb",
            compact: "#16a34a",
            creative: "#0f766e",
        };
        const accent = accentMap[tmpl] || "#2563eb";

        const fullName = (val("full_name") || "YOUR FULL NAME").toUpperCase();
        const rawTitle = val("title") || "FULL STACK WEB DEVELOPER";
        const roleTitle = rawTitle.toUpperCase() === "RESUME" ? "" : rawTitle.toUpperCase();

        const rawContactItems = [
            val("email"),
            val("phone"),
            ...val("links").split(/\s*[|•]\s*/),
        ]
            .map((s) => s.trim())
            .filter(Boolean);
        const dedupContacts = [];
        const seenLower = new Set();
        for (const item of rawContactItems) {
            const key = item.toLowerCase().replace(/\/+$/, "");
            if (!seenLower.has(key)) {
                seenLower.add(key);
                dedupContacts.push(escapeHtml(item));
            }
        }
        const contactParts = dedupContacts;

        const skillsHtml = formatSkillsBlock(val("skills"), false);

        let html = "";
        if (tmpl === "modern_sidebar") {
            const darkSkillsHtml = formatSkillsBlock(val("skills"), true);

            html = `
                <div class="resume-2col-grid">
                    <div class="resume-2col-sidebar">
                        <h2 class="pdf-editable" contenteditable="true" data-bind-field="full_name"
                            style="color:#ffffff;font-size:1.25rem;font-weight:800;margin-bottom:2px;">${escapeHtml(val("full_name") || "Your Name")}</h2>
                        <div class="pdf-editable" contenteditable="true" data-bind-field="title"
                            style="color:#38bdf8;font-size:0.72rem;font-weight:700;letter-spacing:0.06em;margin-bottom:14px;">${escapeHtml(roleTitle)}</div>

                        <div style="color:#38bdf8;font-size:0.7rem;font-weight:800;letter-spacing:0.07em;border-bottom:1px solid rgba(255,255,255,0.15);padding-bottom:3px;margin-bottom:6px;">CONTACT</div>
                        <div style="font-size:0.76rem;color:#cbd5e1;margin-bottom:14px;word-break:break-word;">
                            ${contactParts.map((c) => `<div class="mb-1">${c}</div>`).join("")}
                        </div>

                        <div style="color:#38bdf8;font-size:0.7rem;font-weight:800;letter-spacing:0.07em;border-bottom:1px solid rgba(255,255,255,0.15);padding-bottom:3px;margin-bottom:6px;">TECHNICAL SKILLS</div>
                        <div class="pdf-editable mb-3" contenteditable="true" data-bind-field="skills" data-is-skills="1">
                            ${darkSkillsHtml}
                        </div>

                        <div style="color:#38bdf8;font-size:0.7rem;font-weight:800;letter-spacing:0.07em;border-bottom:1px solid rgba(255,255,255,0.15);padding-bottom:3px;margin-bottom:6px;">EDUCATION</div>
                        <div class="pdf-editable mb-3" contenteditable="true" data-bind-field="education" style="font-size:0.76rem;color:#e2e8f0;white-space:pre-wrap;">${escapeHtml(val("education")) || "Click to add education..."}</div>

                        ${
                            val("certificates")
                                ? `<div style="color:#38bdf8;font-size:0.7rem;font-weight:800;letter-spacing:0.07em;border-bottom:1px solid rgba(255,255,255,0.15);padding-bottom:3px;margin-bottom:6px;">CERTIFICATIONS</div>
                                   <div class="pdf-editable" contenteditable="true" data-bind-field="certificates" style="font-size:0.75rem;color:#cbd5e1;white-space:pre-wrap;">${escapeHtml(val("certificates"))}</div>`
                                : ""
                        }
                    </div>
                    <div class="resume-2col-main">
                        <div class="mb-3">
                            <div class="pdf-sec-title" style="color:#0f172a;margin-top:0;">PROFESSIONAL SUMMARY</div>
                            <div class="pdf-editable" contenteditable="true" data-bind-field="summary">
                                ${formatBlockLines(val("summary"), false) || `<div class="text-muted small">Click to type professional summary...</div>`}
                            </div>
                        </div>
                        <div class="mb-3">
                            <div class="pdf-sec-title" style="color:#0f172a;">FEATURED PROJECTS</div>
                            <div class="pdf-editable" contenteditable="true" data-bind-field="projects">
                                ${formatBlockLines(val("projects"), true) || `<div class="text-muted small">Click to type projects...</div>`}
                            </div>
                        </div>
                        <div class="mb-2">
                            <div class="pdf-sec-title" style="color:#0f172a;">WORK &amp; INTERNSHIP EXPERIENCE</div>
                            <div class="pdf-editable" contenteditable="true" data-bind-field="experience">
                                ${formatBlockLines(val("experience"), true) || `<div class="text-muted small">Click to type experience...</div>`}
                            </div>
                        </div>
                    </div>
                </div>
            `;
        } else {
            const sectionDefs = [
                { id: "summary", heading: "PROFESSIONAL SUMMARY", body: formatBlockLines(val("summary"), false) },
                { id: "skills", heading: "TECHNICAL SKILLS & TOOLS", body: skillsHtml, isSkills: true },
                { id: "projects", heading: "PROJECTS & PORTFOLIO WORK", body: formatBlockLines(val("projects"), true) },
                { id: "experience", heading: "WORK & INTERNSHIP EXPERIENCE", body: formatBlockLines(val("experience"), true) },
                { id: "education", heading: "EDUCATION", body: formatBlockLines(val("education"), false) },
                { id: "certificates", heading: "CERTIFICATIONS & ACHIEVEMENTS", body: formatBlockLines(val("certificates"), false) },
            ];

            html = `
                <div class="text-center mb-2">
                    <h2 class="pdf-editable" contenteditable="true" data-bind-field="full_name"
                        style="color:#0f172a;margin-bottom:2px;font-size:1.45rem;font-weight:800;letter-spacing:0.03em;">${escapeHtml(fullName)}</h2>
                    ${
                        roleTitle
                            ? `<div class="pdf-editable" contenteditable="true" data-bind-field="title"
                                   style="color:${accent};font-size:0.76rem;font-weight:800;letter-spacing:0.08em;margin-bottom:4px;">${escapeHtml(roleTitle)}</div>`
                            : ""
                    }
                    <div style="font-size:0.8rem;color:#475569;">${contactParts.join(" &bull; ")}</div>
                </div>
                <hr style="border-top:2px solid #0f172a;opacity:0.85;margin:6px 0 12px 0;">
            `;

            for (const sec of sectionDefs) {
                const rawVal = val(sec.id);
                if (!rawVal && sec.id === "certificates") continue;
                html += `
                    <div class="mb-2">
                        <div class="pdf-sec-title" style="color:${accent};">${sec.heading}</div>
                        <div class="pdf-editable" contenteditable="true" data-bind-field="${sec.id}" data-is-skills="${sec.isSkills ? "1" : "0"}">
                            ${sec.body || `<div class="text-muted small">Click to type ${sec.heading.toLowerCase()}...</div>`}
                        </div>
                    </div>
                `;
            }
        }

        previewBox.innerHTML = html;

        // Bind two-way direct editing on the PDF sheet back to the form inputs
        previewBox.querySelectorAll(".pdf-editable").forEach((editEl) => {
            const fieldId = editEl.dataset.bindField;
            const isSkills = editEl.dataset.isSkills === "1";

            if (isSkills) {
                editEl.addEventListener("focus", () => {
                    const inputEl = document.getElementById("skills");
                    editEl.textContent = inputEl ? inputEl.value : "";
                });
            }

            editEl.addEventListener("input", () => {
                const inputEl = document.getElementById(fieldId);
                if (!inputEl) return;
                if (fieldId === "full_name" || fieldId === "title" || isSkills) {
                    inputEl.value = (editEl.textContent || "").trim();
                } else {
                    inputEl.value = htmlToPlainLines(editEl);
                }
            });

            editEl.addEventListener("blur", () => {
                updatePreview();
            });
        });
    };

    fields.forEach((id) => {
        const el = document.getElementById(id);
        if (el) el.addEventListener("input", updatePreview);
    });
    if (templateSelect) templateSelect.addEventListener("change", updatePreview);
    updatePreview();

    // Studio Save & Export buttons
    document.getElementById("studio-save-btn")?.addEventListener("click", () => {
        mainForm?.requestSubmit();
    });
    document.getElementById("studio-export-btn")?.addEventListener("click", () => {
        if (!mainForm) return;
        let hidden = mainForm.querySelector("input[name='export_after_save']");
        if (!hidden) {
            hidden = document.createElement("input");
            hidden.type = "hidden";
            hidden.name = "export_after_save";
            mainForm.appendChild(hidden);
        }
        hidden.value = "1";
        mainForm.requestSubmit();
    });

    // 7-Step Wizard Navigation
    let currentStep = 1;
    const totalSteps = 7;
    const stepNames = {
        1: "Contact (Personal Info)",
        2: "Skills (Tech Stack)",
        3: "Education (Degrees & GPA)",
        4: "Projects (Portfolio Work)",
        5: "Experience (Work & Internships)",
        6: "Summary & Certificates",
        7: "Export (Review & PDF)",
    };

    const goToStep = (step) => {
        currentStep = Math.max(1, Math.min(totalSteps, step));
        document.querySelectorAll(".wizard-step").forEach((el) => {
            el.classList.toggle("d-none", Number(el.dataset.step) !== currentStep);
        });
        document.querySelectorAll(".step-pill").forEach((pill) => {
            const s = Number(pill.dataset.step);
            pill.classList.remove("active", "done");
            if (s === currentStep) pill.classList.add("active");
            else if (s < currentStep) pill.classList.add("done");
        });
        document.querySelectorAll(".stepper-seg").forEach((seg) => {
            const s = Number(seg.dataset.seg);
            seg.classList.remove("active", "done");
            if (s === currentStep) seg.classList.add("active");
            else if (s < currentStep) seg.classList.add("done");
        });
        const pct = Math.round((currentStep / totalSteps) * 100);
        document.getElementById("step-title-label").textContent = `Step ${currentStep} of ${totalSteps}: ${stepNames[currentStep]}`;
        document.getElementById("step-pct-badge").textContent = `${pct}% Completed`;
        document.getElementById("footer-step-text").textContent = `Step ${currentStep} of ${totalSteps}`;
        document.getElementById("prev-step-btn").disabled = currentStep === 1;
        document.getElementById("next-step-btn").disabled = currentStep === totalSteps;
    };

    document.querySelectorAll(".step-pill").forEach((pill) => {
        pill.addEventListener("click", () => goToStep(Number(pill.dataset.step)));
    });
    document.getElementById("prev-step-btn")?.addEventListener("click", () => goToStep(currentStep - 1));
    document.getElementById("next-step-btn")?.addEventListener("click", () => goToStep(currentStep + 1));

    // Quick-add skill tags
    document.querySelectorAll(".skill-tag-btn").forEach((btn) => {
        btn.addEventListener("click", () => {
            const box = document.getElementById("skills");
            const skill = btn.dataset.skill;
            const current = box.value.trim();
            if (!current) {
                box.value = skill;
            } else if (!current.toLowerCase().includes(skill.toLowerCase())) {
                box.value = `${current}, ${skill}`;
            }
            updatePreview();
        });
    });

    // Full-screen preview toggle
    const studioShell = document.getElementById("preview-studio-shell");
    const fsBtn = document.getElementById("fullscreen-preview-btn");
    const closeFsBtn = document.getElementById("close-fullscreen-btn");
    fsBtn?.addEventListener("click", () => {
        studioShell?.classList.add("preview-fullscreen");
        closeFsBtn?.classList.remove("d-none");
    });
    closeFsBtn?.addEventListener("click", () => {
        studioShell?.classList.remove("preview-fullscreen");
        closeFsBtn?.classList.add("d-none");
    });

    // Reset button & Two-Option Selector ("1. Use Default Resume" vs "2. Create a New Resume")
    const choiceBar = document.getElementById("resume-choice-bar");
    const useDefaultBtn = document.getElementById("opt-use-default-btn");
    const createNewBtn = document.getElementById("opt-create-new-btn");
    let defaultResumeData = null;
    if (choiceBar && choiceBar.dataset.defaultResume) {
        try {
            defaultResumeData = JSON.parse(choiceBar.dataset.defaultResume);
        } catch (e) {
            defaultResumeData = null;
        }
    }

    const setChoiceActive = (mode) => {
        if (!useDefaultBtn || !createNewBtn) return;
        if (mode === "default") {
            useDefaultBtn.classList.remove("btn-outline-primary");
            useDefaultBtn.classList.add("btn-primary");
            createNewBtn.classList.remove("btn-primary");
            createNewBtn.classList.add("btn-outline-primary");
        } else {
            createNewBtn.classList.remove("btn-outline-primary");
            createNewBtn.classList.add("btn-primary");
            useDefaultBtn.classList.remove("btn-primary");
            useDefaultBtn.classList.add("btn-outline-primary");
        }
    };

    useDefaultBtn?.addEventListener("click", () => {
        if (!defaultResumeData) return;
        const mapping = {
            title: defaultResumeData.role_title || "Default Student Resume",
            full_name: defaultResumeData.full_name || "",
            email: defaultResumeData.email || "",
            phone: defaultResumeData.phone || "",
            links: defaultResumeData.links || "",
            summary: defaultResumeData.summary || "",
            education: defaultResumeData.education || "",
            skills: defaultResumeData.skills || "",
            experience: defaultResumeData.experience || "",
            projects: defaultResumeData.projects || "",
            certificates: defaultResumeData.certificates || "",
        };
        Object.entries(mapping).forEach(([id, val]) => {
            const el = document.getElementById(id);
            if (el) el.value = val;
        });
        if (templateSelect && defaultResumeData.template_name) {
            templateSelect.value = defaultResumeData.template_name;
        }
        setChoiceActive("default");
        updatePreview();
    });

    createNewBtn?.addEventListener("click", () => {
        ["summary", "skills", "experience", "projects", "certificates"].forEach((id) => {
            const el = document.getElementById(id);
            if (el) el.value = "";
        });
        const titleEl = document.getElementById("title");
        if (titleEl && (titleEl.value === "Default Student Resume" || !titleEl.value.trim())) {
            titleEl.value = "Full Stack Web Developer";
        }
        setChoiceActive("new");
        updatePreview();
        goToStep(1);
    });

    document.getElementById("reset-builder-btn")?.addEventListener("click", () => {
        if (!confirm("Clear all resume fields in the editor?")) return;
        fields.forEach((id) => {
            if (id === "title") return;
            const el = document.getElementById(id);
            if (el) el.value = "";
        });
        setChoiceActive("new");
        updatePreview();
        goToStep(1);
    });

    // Check ATS Score with AI + Quota -> Personal Key Modal
    const atsBtn = document.getElementById("builder-ats-ai-btn");
    const atsBody = document.getElementById("ats-result-body");
    const atsModalEl = document.getElementById("atsResultModal");
    const keyModalEl = document.getElementById("geminiKeyModal");
    const keyDescEl = document.getElementById("gemini-key-modal-desc");

    const composeCurrentText = () => {
        const val = (id) => (document.getElementById(id)?.value || "").trim();
        return [
            val("full_name"),
            [val("email"), val("phone"), val("links")].filter(Boolean).join(" | "),
            val("summary") ? `Summary\n${val("summary")}` : "",
            val("education") ? `Education\n${val("education")}` : "",
            val("skills") ? `Skills\n${val("skills")}` : "",
            val("experience") ? `Experience\n${val("experience")}` : "",
            val("projects") ? `Projects\n${val("projects")}` : "",
            val("certificates") ? `Certificates\n${val("certificates")}` : "",
        ].filter(Boolean).join("\n\n");
    };

    atsBtn?.addEventListener("click", async () => {
        const text = composeCurrentText();
        const atsModal = atsModalEl ? new bootstrap.Modal(atsModalEl) : null;
        if (atsBody) atsBody.innerHTML = '<div class="text-muted">Running ATS &amp; AI check...</div>';
        atsModal?.show();

        const resp = await fetch("/resumes/builder/ats-ai-check", {
            method: "POST",
            headers: {
                "Content-Type": "application/json",
                "X-CSRFToken": atsBtn.dataset.csrf,
            },
            body: JSON.stringify({
                resume_id: atsBtn.dataset.resumeId || null,
                text,
            }),
        });
        const data = await resp.json();
        if (!resp.ok) {
            if (atsBody) atsBody.innerHTML = `<div class="alert alert-danger">${data.error || "Check failed."}</div>`;
            return;
        }

        const findingsHtml = (data.ats?.findings || [])
            .map((f) => `<li><strong>[${f.result.toUpperCase()}]</strong> ${f.check}: ${f.detail}</li>`)
            .join("");

        let aiHtml = "";
        if (data.ai_feedback) {
            aiHtml = `<hr><h3 class="h6 fw-bold">Gemini AI Summary (${data.key_mode} key)</h3><p class="small">${data.ai_feedback.overall_summary}</p>`;
        } else if (data.quota_exceeded) {
            aiHtml = `<div class="alert alert-warning mt-3 small">${data.ai_message}</div>`;
            if (keyModalEl && keyDescEl) {
                keyDescEl.textContent = "Application API limit is over. Upload/paste your personal Google Gemini API key to continue.";
                setTimeout(() => {
                    atsModal?.hide();
                    new bootstrap.Modal(keyModalEl).show();
                }, 900);
            }
        } else if (data.ai_message) {
            aiHtml = `<div class="alert alert-info mt-3 small">${data.ai_status}: ${data.ai_message}</div>`;
        }

        if (atsBody) {
            atsBody.innerHTML = `
                <div class="mb-2">
                    <span class="h4 fw-bold text-primary">${data.ats.score}/100</span>
                    <span class="badge bg-light text-dark border ms-2">${data.ats.label}</span>
                </div>
                <ul class="small mb-0">${findingsHtml}</ul>
                ${aiHtml}
            `;
        }
    });

    // Save Key from Modal
    const saveKeyBtn = document.getElementById("modal-save-key-btn");
    const keyInput = document.getElementById("modal-gemini-key-input");
    const keyStatus = document.getElementById("modal-key-status");
    saveKeyBtn?.addEventListener("click", async () => {
        const rawKey = (keyInput?.value || "").trim();
        const payload = rawKey
            ? { key_mode: "personal", storage_mode: "session", api_key: rawKey }
            : { key_mode: "application", storage_mode: "session" };

        const resp = await fetch("/settings/ai-key", {
            method: "PUT",
            headers: { "Content-Type": "application/json", "X-CSRFToken": saveKeyBtn.dataset.csrf },
            body: JSON.stringify(payload),
        });
        const resData = await resp.json();
        keyStatus.classList.remove("d-none");
        if (resp.ok) {
            keyStatus.className = "small mb-2 text-success";
            keyStatus.textContent = `Saved! Active mode: ${resData.key_mode}.`;
            setTimeout(() => bootstrap.Modal.getInstance(keyModalEl)?.hide(), 700);
        } else {
            keyStatus.className = "small mb-2 text-danger";
            keyStatus.textContent = resData.error || "Please grant AI consent first.";
        }
    });

    // AI JD Tailor Modal -> Generate & Apply Tailored Content to Resume
    const tailorBtn = document.getElementById("generate-tailor-btn");
    const tailorStatus = document.getElementById("tailor-status-msg");
    const tailorBox = document.getElementById("tailor-results-box");
    const applyTailorBtn = document.getElementById("apply-tailor-btn");
    const tailorTagsEl = document.getElementById("tailor-skills-tags");
    const tailorModalEl = document.getElementById("jdTailorModal");

    tailorBtn?.addEventListener("click", async () => {
        const role = (document.getElementById("tailor-role-input")?.value || "").trim();
        const jdText = (document.getElementById("tailor-jd-input")?.value || "").trim();
        tailorBtn.disabled = true;
        tailorStatus.className = "small text-info mb-2";
        tailorStatus.textContent = "Generating tailored summary & extracting skills...";
        tailorStatus.classList.remove("d-none");

        const resp = await fetch("/resumes/builder/tailor-jd", {
            method: "POST",
            headers: { "Content-Type": "application/json", "X-CSRFToken": tailorBtn.dataset.csrf },
            body: JSON.stringify({ role, jd_text: jdText, resume_text: composeCurrentText() }),
        });
        const data = await resp.json();
        tailorBtn.disabled = false;

        if (!resp.ok) {
            tailorStatus.className = "small text-danger mb-2";
            tailorStatus.textContent = data.error || "Unable to tailor resume.";
            if (data.quota_exceeded && keyModalEl && keyDescEl) {
                keyDescEl.textContent = "Application API limit is over. Upload/paste your personal Google Gemini API key to continue.";
                setTimeout(() => {
                    bootstrap.Modal.getInstance(tailorModalEl)?.hide();
                    new bootstrap.Modal(keyModalEl).show();
                }, 900);
            }
            return;
        }

        tailorStatus.classList.add("d-none");
        const roleOutEl = document.getElementById("tailor-role-out");
        if (roleOutEl) roleOutEl.textContent = data.role || role || "Target Role";
        document.getElementById("tailor-summary-out").value = data.tailored_summary || "";
        document.getElementById("tailor-bullet-out").value = data.suggested_project_bullet || "";

        const updateSelectedCount = () => {
            const count = tailorTagsEl.querySelectorAll("button[data-selected='1']").length;
            const countEl = document.getElementById("tailor-skills-count");
            if (countEl) countEl.textContent = String(count);
        };

        tailorTagsEl.innerHTML = "";
        (data.extracted_skills || []).forEach((sk) => {
            const pill = document.createElement("button");
            pill.type = "button";
            pill.className = "btn btn-sm btn-primary";
            pill.dataset.selected = "1";
            pill.dataset.skill = sk;
            pill.textContent = sk;
            pill.addEventListener("click", () => {
                const active = pill.dataset.selected === "1";
                pill.dataset.selected = active ? "0" : "1";
                pill.className = active ? "btn btn-sm btn-outline-secondary" : "btn btn-sm btn-primary";
                updateSelectedCount();
            });
            tailorTagsEl.appendChild(pill);
        });
        updateSelectedCount();

        tailorBox.classList.remove("d-none");
        applyTailorBtn.classList.remove("d-none");
    });

    document.getElementById("copy-tailor-summary-btn")?.addEventListener("click", () => {
        const sumText = document.getElementById("tailor-summary-out")?.value || "";
        navigator.clipboard?.writeText(sumText);
    });

    applyTailorBtn?.addEventListener("click", () => {
        const newRole = (document.getElementById("tailor-role-out")?.textContent || "").trim();
        const newSummary = (document.getElementById("tailor-summary-out")?.value || "").trim();
        const newBullet = (document.getElementById("tailor-bullet-out")?.value || "").trim();
        const selectedSkills = Array.from(tailorTagsEl.querySelectorAll("button[data-selected='1']")).map(
            (b) => b.dataset.skill
        );

        if (newRole) {
            const titleField = document.getElementById("title");
            if (titleField) titleField.value = newRole;
        }
        if (newSummary) {
            const sumField = document.getElementById("summary");
            if (sumField) sumField.value = newSummary;
        }
        if (selectedSkills.length) {
            const skField = document.getElementById("skills");
            if (skField) {
                const existing = skField.value.split(",").map((s) => s.trim()).filter(Boolean);
                const merged = [...existing];
                selectedSkills.forEach((s) => {
                    if (!merged.some((e) => e.toLowerCase() === s.toLowerCase())) merged.push(s);
                });
                skField.value = merged.join(", ");
            }
        }
        if (newBullet) {
            const projField = document.getElementById("projects");
            if (projField) {
                projField.value = projField.value.trim()
                    ? `${projField.value.trim()}\n• ${newBullet}`
                    : `• ${newBullet}`;
            }
        }
        updatePreview();
        bootstrap.Modal.getInstance(tailorModalEl)?.hide();
    });
});
