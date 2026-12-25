# Smart-Hire AI

An AI-powered resume screening and recruitment platform built with Flask, Google Gemini, and Supabase PostgreSQL. It automates resume-to-job-description semantic matching, computes ATS and skill coverage scores, generates structured executive summaries and downloadable PDF reports, and provides an evidence-grounded AI interview assistant — all inside a clean glassmorphism UI deployed on Render.

---

## Features

- **Semantic Matching (Render-Optimized):** Compares uploaded resumes against job descriptions using batched **Gemini embeddings** (`gemini-embedding-001`, 768-d) running in parallel with summary generation, with an automatic local **`TF-IDF` (`scikit-learn`) fallback** if the API is unavailable or rate-limited.
- **Accurate ATS & Skills Analysis:** Uses word-boundary regex matching (`skill_in_text`) to identify matched and missing skills without false substring hits (e.g., `c` vs `experience`/`c++`, `java` vs `javascript`), paired with deterministic ATS scoring.
- **Structured AI Summaries & PDF Reports:** Generates concise 4-line summaries (`Role`, `Experience`, `Top Skills`, `Recommendation`) and renders them cleanly as a structured grid on the candidate profile page and in downloadable **ReportLab** PDF reports with color-coded recommendation badges.
- **Batch AI Interview Assistant:** Answers multiple recruiter questions at once with dynamic token scaling and automatic batching (8 questions per request), returning grounded resume evidence and color-coded statuses (`matched`, `partial`, `missing`).
- **Grouped History Views:** Groups repeated screenings and saved interview sessions by candidate inside collapsible accordion cards, complete with live search and inline question previews.
- **Multi-Tenant Security:** Per-recruiter data isolation with `Flask-Login`, hashed passwords, `Flask-WTF` CSRF protection across all forms and API calls, `POST`-only state-changing routes (`/delete`, `/logout`), 10 MB upload cap, `.pdf` magic-header validation, hardened session cookies, and automatic static asset cache busting (`?v=<mtime>`).
- **Glassmorphism UI:** Responsive frosted-glass design system using a botanical slate palette (`#404E3B`, `#7B9669`, `#6C8480`, `#BAC8B1`, `#E6E6E6`) with preserved semantic status colors and a separate 5-tile footer.

---

## Tech Stack

| Layer | Technology |
| :--- | :--- |
| **Backend** | Python 3.11+, Flask 3, Flask-SQLAlchemy, Flask-Login, Flask-WTF, Gunicorn |
| **AI & Matching** | Google GenAI (`google-genai`), `gemini-embedding-001`, `gemini-3.5-flash-lite` / `gemini-3.5-flash`, `scikit-learn` (`TF-IDF` fallback) |
| **Database** | Supabase PostgreSQL (`psycopg2-binary`, `postgresql+psycopg2://` driver) / SQLite for local fallback |
| **PDF Processing** | `pypdf` (text extraction), `reportlab` (report generation) |
| **Frontend** | Jinja2, Bootstrap 5.3.7, Bootstrap Icons, AOS, tsParticles, custom glassmorphism CSS |
| **Hosting** | Render Web Service (Free tier, 512 MB RAM) |

---

## Project Structure

```text
Smart-Hire-AI/
├── main.py                      # Flask app, routes, Gemini pipeline, PDF builder, DB models
├── requirements.txt             # Compatible pinned Python dependencies
├── render.yaml                  # Render blueprint configuration
├── Dockerfile                   # Optional container deployment config
├── Procfile                     # Gunicorn process entry
├── runtime.txt                  # Python runtime hint
├── migrations_proposed.sql      # Optional PostgreSQL/SQLite index migration SQL
├── test_auth_and_ownership.py   # Isolated in-memory unit test suite (15 tests)
├── static/
│   ├── style.css                # Unified glassmorphism design system & footer tiles
│   ├── history.css              # History page refinements
│   ├── view.css                 # Candidate profile & skill pill styles
│   ├── script.js                # Upload loader, interview assistant fetch (with CSRF), animations
│   └── images/logo.png          # Optimized brand logo & favicon
└── templates/
    ├── _footer.html             # Shared 5-tile frosted-glass footer
    ├── index.html               # Dashboard, upload form, results, live AI assistant
    ├── history.html             # Grouped resume screening history
    ├── view.html                # Candidate profile & structured AI summary
    ├── interview_history.html   # Grouped saved interviews with question previews
    ├── interview_history_detail.html
    ├── login.html
    ├── register.html
    ├── forgot_password.html
    └── reset_password.html
```

---

## Local Setup

1. **Clone the repository:**
   ```bash
   git clone https://github.com/phogaat-mayank/Smart-Hire-AI.git
   cd Smart-Hire-AI
   ```

2. **Create and activate a virtual environment:**
   ```powershell
   # Windows (PowerShell)
   python -m venv .venv
   .venv\Scripts\Activate.ps1
   ```
   ```bash
   # macOS / Linux
   python -m venv .venv
   source .venv/bin/activate
   ```

3. **Install dependencies:**
   ```bash
   pip install -r requirements.txt
   ```

4. **Configure environment variables** in a `.env` file (never commit `.env`):
   ```env
   GEMINI_API_KEY=your_gemini_api_key
   SECRET_KEY=your_random_64_char_secret_key
   DATABASE_URL=postgresql://...   # Supabase PostgreSQL URL (or omit to use local SQLite)
   ```
   Generate a strong `SECRET_KEY`:
   ```bash
   python -c "import secrets; print(secrets.token_hex(32))"
   ```

5. **Run the app:**
   ```bash
   python main.py
   ```
   Open `http://127.0.0.1:5000` in your browser.

---

## Running Tests

Tests force an isolated in-memory SQLite database (`sqlite:///:memory:`) before importing `main`, so your real database is never touched:

```bash
python -m unittest test_auth_and_ownership.py -v
```

---

## Deploying on Render

1. Push your code to GitHub (`main` branch).
2. Create a **Web Service** on [Render](https://dashboard.render.com) connected to this repository (or deploy from `render.yaml`).
3. Use these settings:
   - **Build Command:** `pip install -r requirements.txt`
   - **Start Command:** `gunicorn main:app --bind 0.0.0.0:${PORT:-7860} --timeout 120 --workers 1 --threads 8 --worker-class gthread`
4. Set environment variables in Render:
   - `GEMINI_API_KEY`
   - `DATABASE_URL` (Supabase PostgreSQL connection string — automatically normalized to `postgresql+psycopg2://`)
   - `SECRET_KEY` (required in production)
   - `PYTHON_VERSION` = `3.11.0`

*(Note: For real-world public production use, integrate an email provider like Resend before sharing publicly so password reset links are sent privately instead of displayed on screen.)*

---

## Team

- **Mayank Phogaat** — [LinkedIn](https://www.linkedin.com/in/mayankphogaat/)
- **Aman Chauhan** — [LinkedIn](https://www.linkedin.com/in/amanchauhan1/)

**Repository:** [github.com/phogaat-mayank/Smart-Hire-AI](https://github.com/phogaat-mayank/Smart-Hire-AI)
