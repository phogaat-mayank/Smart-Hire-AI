document.addEventListener("DOMContentLoaded", () => {
    // Initialize AOS
    if (typeof AOS !== "undefined") {
        AOS.init({
            duration: 800,
            once: true
        });
    }

    // Animate progress bars
    document.querySelectorAll(".progress-bar").forEach(bar => {
        const width = bar.style.width;
        bar.style.width = "0%";
        setTimeout(() => {
            bar.style.transition = "width 1.5s ease";
            bar.style.width = width;
        }, 300);
    });

    // Count-up animation on score cards
    document.querySelectorAll(".score-card h2").forEach(el => {
        const text = el.innerText.trim();
        if (!text.includes("%")) return;

        const target = parseFloat(text);
        if (Number.isNaN(target) || target <= 0) return;

        let count = 0;
        const speed = target / 50;
        const precision = 3;
        const timer = setInterval(() => {
            count += speed;
            if (count >= target) {
                count = target;
                clearInterval(timer);
            }
            el.innerText = count.toFixed(precision) + "%";
        }, 20);
    });

    // Auto-scroll to results
    const results = document.getElementById("results");
    if (results) {
        results.scrollIntoView({ behavior: "smooth", block: "start" });
    }

    // Upload form loading state & drag highlight
    const uploadForm = document.getElementById("uploadForm");
    if (uploadForm) {
        uploadForm.addEventListener("submit", () => {
            const button = document.getElementById("submitBtn");
            const text = document.getElementById("btnText");
            const spinner = document.getElementById("loadingSpinner");
            if (button) button.disabled = true;
            if (text) text.style.display = "none";
            if (spinner) spinner.style.display = "inline-block";
            const aiLoader = document.getElementById("aiLoader");
            if (aiLoader) aiLoader.hidden = false;
        });

        const uploadCard = document.querySelector(".upload-card");
        if (uploadCard) {
            ["dragenter", "dragover"].forEach(eventName => uploadCard.addEventListener(eventName, event => {
                event.preventDefault();
                uploadCard.classList.add("drag-active");
            }));
            ["dragleave", "drop"].forEach(eventName => uploadCard.addEventListener(eventName, event => {
                event.preventDefault();
                uploadCard.classList.remove("drag-active");
            }));
        }
    }

    // AI Interview Assistant
    const askButton = document.getElementById("askQuestionBtn");
    const candidateSelect = document.getElementById("candidateSelect");
    const questionInput = document.getElementById("interviewQuestion");
    const answerBox = document.getElementById("interviewAnswer");

    if (askButton && candidateSelect && questionInput && answerBox) {
        const showMessage = (title, message) => {
            answerBox.hidden = false;
            answerBox.replaceChildren();
            const heading = document.createElement("h5");
            heading.textContent = title;
            const text = document.createElement("p");
            text.textContent = message;
            answerBox.append(heading, text);
        };

        const showAnswers = (candidate, answers, historyId) => {
            answerBox.hidden = false;
            answerBox.replaceChildren();
            const heading = document.createElement("h5");
            heading.textContent = `${answers.length} answer${answers.length === 1 ? "" : "s"} for ${candidate}`;
            const list = document.createElement("div");
            list.className = "answer-list";

            answers.forEach((item, index) => {
                const card = document.createElement("article");
                card.className = "answer-card";
                const question = document.createElement("h6");
                question.textContent = `${index + 1}. ${item.question}`;
                const status = document.createElement("span");
                const normalizedStatus = (item.status || "missing").toLowerCase();
                const badgeClass = normalizedStatus === "matched"
                    ? "bg-success"
                    : normalizedStatus === "partial"
                        ? "bg-warning text-dark"
                        : "bg-danger";
                status.className = `badge ${badgeClass} text-capitalize answer-status`;
                status.textContent = normalizedStatus;
                question.append(" ", status);
                const answer = document.createElement("p");
                answer.textContent = item.answer;
                const evidence = document.createElement("p");
                evidence.innerHTML = "<strong>Resume evidence:</strong> ";
                evidence.append(document.createTextNode(item.evidence || "No supporting evidence found."));
                card.append(question, answer, evidence);
                list.append(card);
            });
            answerBox.append(heading, list);
            if (historyId) {
                const historyLink = document.createElement("a");
                historyLink.className = "btn btn-outline-primary btn-sm mt-3";
                historyLink.href = `/interview-history/${historyId}`;
                historyLink.innerHTML = '<i class="bi bi-bookmark-check"></i> View saved answers';
                answerBox.append(historyLink);
            }
        };

        const candidateId = new URLSearchParams(window.location.search).get("candidate");
        if (candidateId) candidateSelect.value = candidateId;

        askButton.addEventListener("click", async () => {
            const selectedCandidateId = candidateSelect.value;
            const questions = questionInput.value.split("\n").map(question => question.trim()).filter(Boolean);

            if (!selectedCandidateId || !questions.length) {
                showMessage("Questions required", "Please select a candidate and add at least one question.");
                return;
            }

            askButton.disabled = true;
            askButton.innerHTML = '<span class="spinner-border spinner-border-sm"></span> Answering...';
            showMessage("Preparing answers...", `The AI is answering all ${questions.length} question${questions.length === 1 ? "" : "s"}.`);

            try {
                const csrfToken = document.querySelector('meta[name="csrf-token"]')?.getAttribute("content") || "";
                const response = await fetch("/api/interview-answer", {
                    method: "POST",
                    headers: {
                        "Content-Type": "application/json",
                        "X-CSRFToken": csrfToken
                    },
                    body: JSON.stringify({ candidate_id: selectedCandidateId, questions })
                });
                const data = await response.json();
                if (!response.ok) throw new Error(data.error || "Unable to generate answers.");
                showAnswers(data.candidate, data.answers, data.history_id);
            } catch (error) {
                showMessage("Unable to answer right now", error.message);
            } finally {
                askButton.disabled = false;
                askButton.innerHTML = '<i class="bi bi-send-fill"></i> Get Answers';
            }
        });

        questionInput.addEventListener("keydown", event => {
            if ((event.ctrlKey || event.metaKey) && event.key === "Enter") askButton.click();
        });
    }

    // Password visibility toggles
    document.querySelectorAll(".toggle-password-btn").forEach(button => {
        button.addEventListener("click", function () {
            const input = document.getElementById(this.getAttribute("data-target"));
            const icon = this.querySelector("i");
            if (!input) return;

            const show = input.type === "password";
            input.type = show ? "text" : "password";
            if (icon) {
                icon.classList.toggle("bi-eye", !show);
                icon.classList.toggle("bi-eye-slash", show);
            }
        });
    });
});
