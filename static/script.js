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
        const showMessage = (title, message, isError = false) => {
            answerBox.hidden = false;
            answerBox.classList.toggle("is-error", isError);
            answerBox.replaceChildren();
            const heading = document.createElement("h5");
            if (isError) {
                const icon = document.createElement("i");
                icon.className = "bi bi-exclamation-triangle-fill me-2";
                heading.append(icon);
            }
            heading.append(document.createTextNode(title));
            const text = document.createElement("p");
            text.textContent = message;
            answerBox.append(heading, text);
        };

        const showAnswers = (candidate, answers, historyId, guestRemaining = null) => {
            answerBox.hidden = false;
            answerBox.classList.remove("is-error");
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
            } else if (!window.isAuthenticated) {
                const note = document.createElement("div");
                note.className = "d-flex flex-wrap align-items-center justify-content-between gap-2 mt-3 pt-2 border-top small text-muted";
                const noteText = document.createElement("span");
                if (typeof guestRemaining === "number") {
                    noteText.textContent = guestRemaining > 0
                        ? `${guestRemaining} of 10 free guest ${guestRemaining === 1 ? "question" : "questions"} remaining. Sign in to save answers & get unlimited questions.`
                        : "All 10 free guest questions used. Sign in or create an account to save answers & ask more.";
                } else {
                    noteText.textContent = "Sign in or create an account to save answers and ask unlimited questions.";
                }
                const signInBtn = document.createElement("button");
                signInBtn.type = "button";
                signInBtn.className = "btn btn-outline-primary btn-sm";
                signInBtn.innerHTML = '<i class="bi bi-box-arrow-in-right me-1"></i> Sign In';
                signInBtn.addEventListener("click", () => window.openAuthModal?.("Sign in to save answers and continue using AI Interview Assistant."));
                note.append(noteText, signInBtn);
                answerBox.append(note);
            }
        };

        const candidateId = new URLSearchParams(window.location.search).get("candidate");
        if (candidateId) candidateSelect.value = candidateId;

        askButton.addEventListener("click", async () => {
            const selectedCandidateId = candidateSelect.value;
            const questions = questionInput.value.split("\n").map(question => question.trim()).filter(Boolean);

            if (!selectedCandidateId || !questions.length) {
                showMessage("Questions required", "Please select a candidate and add at least one question.", true);
                return;
            }

            if (!window.isAuthenticated && typeof window.guestQuestionsRemaining === "number") {
                if (window.guestQuestionsRemaining <= 0) {
                    const msg = "You've used all 10 free guest interview questions. Please sign in or create an account to continue.";
                    showMessage("Guest limit reached", msg, true);
                    window.openAuthModal?.(msg);
                    return;
                }
                if (questions.length > window.guestQuestionsRemaining) {
                    const rem = window.guestQuestionsRemaining;
                    showMessage("Guest limit reached", `You have ${rem} free guest interview ${rem === 1 ? "question" : "questions"} left (out of 10). Submit fewer questions or sign in for unlimited questions.`, true);
                    return;
                }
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
                if (typeof data.guest_remaining === "number") {
                    window.guestQuestionsRemaining = data.guest_remaining;
                }
                if (response.status === 401 && data.auth_required) {
                    showMessage("Sign in required", data.error, true);
                    window.openAuthModal?.(data.error);
                    return;
                }
                if (!response.ok) throw new Error(data.error || "Unable to generate answers.");
                showAnswers(data.candidate, data.answers, data.history_id, data.guest_remaining);
            } catch (error) {
                showMessage("Unable to answer right now", error.message, true);
            } finally {
                askButton.disabled = false;
                askButton.innerHTML = '<i class="bi bi-send-fill"></i> Get Answers';
            }
        });

        questionInput.addEventListener("keydown", event => {
            if ((event.ctrlKey || event.metaKey) && event.key === "Enter") askButton.click();
        });
    }

    // In-page Auth Modal (login / register without leaving current page)
    const authModalEl = document.getElementById("authModal");
    if (authModalEl && typeof bootstrap !== "undefined") {
        const authModal = new bootstrap.Modal(authModalEl);
        const modalSubtitle = document.getElementById("authModalSubtitle");
        const modalError = document.getElementById("authModalError");
        let pendingNextUrl = null;

        const showModalError = (msg) => {
            if (!modalError) return;
            if (!msg) {
                modalError.hidden = true;
                modalError.textContent = "";
                return;
            }
            modalError.textContent = msg;
            modalError.hidden = false;
        };

        window.openAuthModal = (subtitle, nextUrl = null) => {
            pendingNextUrl = nextUrl;
            showModalError("");
            if (modalSubtitle) {
                modalSubtitle.textContent = subtitle || "Access your saved history, interviews, and unlimited features.";
            }
            authModal.show();
        };

        document.getElementById("openAuthModalBtn")?.addEventListener("click", () => {
            window.openAuthModal("Sign in or create a free account to unlock History, Saved Answers, and unlimited AI interviews.");
        });

        document.querySelectorAll('a[data-requires-auth="true"]').forEach(link => {
            link.addEventListener("click", event => {
                if (!window.isAuthenticated) {
                    event.preventDefault();
                    const label = link.textContent.trim() || "this page";
                    window.openAuthModal(`Sign in or create a free account to access ${label}.`, link.getAttribute("href"));
                }
            });
        });

        const applyAuthenticatedState = (user, newCsrfToken) => {
            window.isAuthenticated = true;
            if (newCsrfToken) {
                const meta = document.querySelector('meta[name="csrf-token"]');
                if (meta) meta.setAttribute("content", newCsrfToken);
                document.querySelectorAll('input[name="csrf_token"]').forEach(inp => {
                    inp.value = newCsrfToken;
                });
            }
            const navAuth = document.getElementById("navAuthControls");
            if (navAuth && user) {
                const initial = (user.name || "U").trim().charAt(0).toUpperCase();
                const badge = document.createElement("div");
                badge.className = "user-profile-badge d-none d-lg-flex align-items-center gap-2 px-3 py-2 rounded-3 bg-white shadow-sm border";
                const avatar = document.createElement("span");
                avatar.className = "user-avatar-circle";
                avatar.textContent = initial;
                const nameSpan = document.createElement("span");
                nameSpan.className = "user-name-text fw-semibold small text-truncate";
                nameSpan.style.maxWidth = "140px";
                nameSpan.textContent = user.name || "Account";
                badge.append(avatar, nameSpan);

                const logoutForm = document.createElement("form");
                logoutForm.className = "d-inline m-0";
                logoutForm.method = "POST";
                logoutForm.action = "/logout";
                const csrfInput = document.createElement("input");
                csrfInput.type = "hidden";
                csrfInput.name = "csrf_token";
                csrfInput.value = newCsrfToken || "";
                const logoutBtn = document.createElement("button");
                logoutBtn.className = "btn btn-outline-danger nav-button";
                logoutBtn.type = "submit";
                logoutBtn.title = "Sign out";
                logoutBtn.innerHTML = '<i class="bi bi-box-arrow-right"></i> <span class="d-none d-sm-inline">Logout</span>';
                logoutForm.append(csrfInput, logoutBtn);

                navAuth.replaceChildren(badge, logoutForm);
            }
        };

        const handleAuthForm = (formId, defaultError) => {
            const form = document.getElementById(formId);
            if (!form) return;
            form.addEventListener("submit", async event => {
                event.preventDefault();
                showModalError("");
                const submitBtn = form.querySelector('button[type="submit"]');
                const originalHtml = submitBtn ? submitBtn.innerHTML : "";
                if (submitBtn) {
                    submitBtn.disabled = true;
                    submitBtn.innerHTML = '<span class="spinner-border spinner-border-sm me-1"></span> Please wait...';
                }
                try {
                    const response = await fetch(form.getAttribute("action"), {
                        method: "POST",
                        headers: { "X-Requested-With": "fetch" },
                        body: new FormData(form)
                    });
                    const data = await response.json();
                    if (!response.ok || !data.ok) {
                        showModalError(data.error || defaultError);
                        return;
                    }
                    applyAuthenticatedState(data.user, data.csrf_token);
                    authModal.hide();
                    if (pendingNextUrl) {
                        const target = pendingNextUrl;
                        pendingNextUrl = null;
                        window.location.href = target;
                    }
                } catch (err) {
                    showModalError("Something went wrong. Please try again.");
                } finally {
                    if (submitBtn) {
                        submitBtn.disabled = false;
                        submitBtn.innerHTML = originalHtml;
                    }
                }
            });
        };

        handleAuthForm("modalLoginForm", "Invalid email or password.");
        handleAuthForm("modalRegisterForm", "Unable to create account.");

        document.querySelectorAll('#authModalTabs button[data-bs-toggle="pill"]').forEach(tab => {
            tab.addEventListener("shown.bs.tab", () => showModalError(""));
        });
    }

    // Prefetch internal nav pages on hover/touch for near-instant switching
    const prefetched = new Set();
    document.querySelectorAll('a[href^="/"]').forEach(link => {
        const href = link.getAttribute("href");
        if (!href || href.startsWith("/#") || href.startsWith("/report/") || href.startsWith("/logout")) return;
        const doPrefetch = () => {
            if (!window.isAuthenticated && link.dataset.requiresAuth === "true") return;
            if (prefetched.has(href) || href === window.location.pathname) return;
            prefetched.add(href);
            const pf = document.createElement("link");
            pf.rel = "prefetch";
            pf.href = href;
            document.head.appendChild(pf);
        };
        link.addEventListener("mouseenter", doPrefetch, { once: true });
        link.addEventListener("touchstart", doPrefetch, { once: true, passive: true });
    });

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
