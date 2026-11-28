(function () {
    const root = document.getElementById("quiz-root");
    if (!root) return;
    const $ = (id) => document.getElementById(id);
    const ROUND = 8;
    let bank = {}, qs = [], idx = 0, score = 0, answered = false;

    const shuffle = (a) => a.map((v) => [Math.random(), v]).sort((x, y) => x[0] - y[0]).map((p) => p[1]);
    const show = (el, on) => el.classList.toggle("d-none", !on);

    function render() {
        const q = qs[idx];
        answered = false;
        $("quiz-progress").textContent = "Question " + (idx + 1) + " of " + qs.length;
        $("quiz-score").textContent = "Score: " + score;
        $("quiz-question").textContent = q.q;
        const box = $("quiz-options");
        box.textContent = "";
        q.options.forEach((opt, i) => {
            const b = document.createElement("button");
            b.type = "button";
            b.className = "quiz-option";
            b.textContent = String.fromCharCode(65 + i) + ". " + opt;
            b.addEventListener("click", () => choose(i, b));
            box.appendChild(b);
        });
        show($("quiz-explain"), false);
        show($("quiz-next"), false);
    }

    function choose(i, btn) {
        if (answered) return;
        answered = true;
        const q = qs[idx];
        const buttons = $("quiz-options").children;
        for (let k = 0; k < buttons.length; k++) buttons[k].disabled = true;
        buttons[q.answer].classList.add("correct");
        if (i === q.answer) score++; else btn.classList.add("wrong");
        $("quiz-score").textContent = "Score: " + score;
        $("quiz-explain").textContent = q.explain;
        show($("quiz-explain"), true);
        $("quiz-next").textContent = idx + 1 < qs.length ? "Next" : "Finish";
        show($("quiz-next"), true);
    }

    function start() {
        qs = shuffle(bank[$("quiz-topic").value]).slice(0, ROUND);
        idx = 0; score = 0;
        show($("quiz-result"), false);
        show($("quiz-card"), true);
        render();
    }

    $("quiz-start").addEventListener("click", start);
    $("quiz-again").addEventListener("click", start);
    $("quiz-next").addEventListener("click", () => {
        idx++;
        if (idx < qs.length) return render();
        show($("quiz-card"), false);
        const pct = Math.round((score / qs.length) * 100);
        $("quiz-final").textContent = "You scored " + score + " / " + qs.length + " (" + pct + "%).";
        show($("quiz-result"), true);
    });

    fetch(root.dataset.src)
        .then((r) => r.json())
        .then((data) => {
            bank = data;
            const sel = $("quiz-topic");
            Object.keys(bank).forEach((t) => {
                const o = document.createElement("option");
                o.value = t;
                o.textContent = t;
                sel.appendChild(o);
            });
        });
})();
