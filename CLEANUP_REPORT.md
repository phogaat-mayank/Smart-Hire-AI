# Smart-Hire AI — Codebase Cleanup, Database & Security Audit Report

**Date:** 2026-12-25  
**Git Backup Checkpoint:** Branch `backup/pre-cleanup-checkpoint` created before modifications (plus working patch saved to `$env:TEMP\pre_cleanup_working.patch`).  
**Database Safety:** Zero production/local database rows, tables, or columns were deleted or modified.

---

## 1. Issues Identified
- **Security (Critical/High):**
  - Hardcoded `SECRET_KEY` fallback used silently even in production (`SECRET_KEY` not set in `.env`).
  - `/forgot-password` exposed live password reset links directly in the HTTP response and revealed whether an email exists.
  - No CSRF protection across POST forms/API endpoints.
  - State-changing `GET` routes (`/delete/<int:id>`, `/logout`).
  - No upload size limit (`MAX_CONTENT_LENGTH`) or PDF magic-bytes verification.
  - Missing hardened session cookie flags (`HttpOnly`, `SameSite`, `Secure`).
- **Database:**
  - Missing composite `(owner_id, created_at)` indexes for frequent filtered/sorted queries and missing index on FK `interview_session.candidate_id`.
  - Unused legacy column `resume_result.ai_interview`.
  - Nullable `owner_id` columns (kept for legacy compatibility).
  - SQLite `PRAGMA foreign_keys` disabled by default.
  - `test_auth_and_ownership.py` previously dropped tables in real `instance/results.db` (fixed prior to cleanup).
  - `.env` defines a `postgresql` `DATABASE_URL`, but `psycopg2-binary` is not installed in `.venv`.
- **Code & Assets:**
  - Unused `import time`, dead `load_interview_questions()` function (referenced missing `questions/interview_questions.txt`).
  - Unused `templates/interview.html` (76 lines, never rendered by any route).
  - Unused `latest_jd` query in `view()` route.
  - N+1 query in `interview_history()` accessing `session.candidate.candidate_name`.
  - Misplaced `<meta>` tags inside `<body>` and empty placeholder `<div class="row">` in `templates/index.html`.
  - Inconsistent Bootstrap versions (`5.3.3` vs `5.3.7`) across templates.
  - Unformatted `candidate.ats_score` in `templates/index.html` dropdown.
  - 6 separate `DOMContentLoaded` listeners in `static/script.js`.
  - `render.yaml` `startCommand` omitted `--threads 8 --worker-class gthread`.
  - Tracked ignored artifacts in Git: `instance/results.db`, `__pycache__/main.cpython-311.pyc`, `models/CACHEDIR.TAG`.
  - Unrelated untracked Quantum Computing files in project root and `tmp/`.
  - Missing `.dockerignore`.
  - Unpinned dependencies in `requirements.txt`; `PyPDF2` is archived/deprecated.

---

## 2. Files Modified
| File | Changes |
| :--- | :--- |
| `main.py` | Removed unused `import time`, dead `load_interview_questions()`, and unused `latest_jd` query in `view()`. Sorted imports. Added `MAX_CONTENT_LENGTH` (10 MB) + `413` handler, PDF extension & `%PDF-` magic-header validation, hardened session cookie flags, fail-closed `SECRET_KEY` check in production, production guard on `/forgot-password` (stops exposing reset links/account existence when `RENDER`/`SPACE_ID`/`FLASK_ENV=production`), SQLite `PRAGMA foreign_keys=ON` listener, composite `(owner_id, created_at)` indexes + `candidate_id` index on models, and `joinedload(InterviewSession.candidate)` to fix N+1 queries. |
| `templates/index.html` | Moved `<meta charset>` and `<meta name="viewport">` into `<head>`, removed empty placeholder `<div>`, formatted `candidate.ats_score` with `'%.3f'|format(...)`. |
| `templates/history.html` | Standardized Bootstrap CDN from `5.3.3` → `5.3.7`. |
| `templates/view.html` | Standardized Bootstrap CDN from `5.3.3` → `5.3.7` (also earlier updated to structured summary grid & skill pills). |
| `templates/interview_history.html` | Standardized Bootstrap CDN from `5.3.3` → `5.3.7`. |
| `templates/interview_history_detail.html` | Standardized Bootstrap CDN from `5.3.3` → `5.3.7`. |
| `static/script.js` | Consolidated 6 separate `DOMContentLoaded` listeners into 1 clean listener; added `NaN`/zero guard for score count-up and clean toggle logic without changing behavior. |
| `render.yaml` | Aligned `startCommand` with `--threads 8 --worker-class gthread` (matching `Dockerfile` and `Procfile`). |
| `requirements.txt` | Pinned compatible version ranges matching installed versions (no major upgrades). Earlier removed `sentence-transformers` (PyTorch) for Render 512 MB RAM compatibility. |
| `.dockerignore` *(new)* | Excludes `.git`, `.env`, `.venv`, `tmp/`, `instance/`, `models/`, `__pycache__/`, `*.docx`, `build_quantum_practical.py`, test files, and report/SQL files from Docker images. |
| `migrations_proposed.sql` *(new)* | Non-destructive index SQL plus commented optional migrations requiring manual review & backup. |
| `test_auth_and_ownership.py` | *(Fixed immediately prior)* Sets `DATABASE_URL=sqlite:///:memory:` before importing `main` with an assertion guard so tests can never touch real DBs. |

---

## 3. Files Removed & Why
- **From Git tracking only (`git rm --cached`, kept safely on disk):**
  - `instance/results.db` — local SQLite DB listed in `.gitignore`.
  - `__pycache__/main.cpython-311.pyc` — Python bytecode cache listed in `.gitignore`.
  - `models/CACHEDIR.TAG` — obsolete local Hugging Face cache tag listed in `.gitignore`.
- **Deleted from disk:** None. Destructive deletions (`templates/interview.html`, `build_quantum_practical.py`, `Quantum_Computing_Practical_File.docx`, `tmp/`) are held pending explicit approval.

---

## 4. Duplicate & Dead Code Eliminated
- Removed unused `import time` in `main.py`.
- Removed dead `load_interview_questions()` function in `main.py`.
- Removed redundant `latest_jd` DB query in `view()`.
- Removed empty placeholder `<div class="row">` in `templates/index.html`.
- Consolidated 6 duplicate `DOMContentLoaded` registrations in `static/script.js` into 1.
- Earlier eliminated `sentence-transformers` / `torch` startup bloat in favor of batched Gemini embeddings + `TF-IDF` fallback.

---

## 5. Database Issues Identified
- **Schema audited (SQLite `instance/results.db`):** `user` (1 row), `resume_result` (0 rows), `job_description` (0 rows), `interview_session` (0 rows); 0 FK violations, 0 duplicate emails, 0 orphaned rows.
- **Indexes added to SQLAlchemy models & `migrations_proposed.sql`:**
  - `ix_resume_result_owner_created (owner_id, created_at)`
  - `ix_job_description_owner_created (owner_id, created_at)`
  - `ix_interview_session_owner_created (owner_id, created_at)`
  - `ix_interview_session_candidate_id (candidate_id)`
- **Enabled `PRAGMA foreign_keys=ON`** on SQLite connections.
- **Fixed N+1 query** in `/interview-history` using `joinedload(InterviewSession.candidate).load_only(ResumeResult.id, ResumeResult.candidate_name)`.
- **Note for existing PostgreSQL DB:** Run the non-destructive `CREATE INDEX IF NOT EXISTS ...` statements from [migrations_proposed.sql](migrations_proposed.sql) after taking a `pg_dump` backup (`db.create_all()` only creates indexes on new tables).

---

## 6. Dependencies Removed or Updated
- **Removed (earlier step):** `sentence-transformers` (eliminated `torch` & `transformers` for Render 512 MB RAM).
- **Pinned to safe compatible ranges in `requirements.txt`:** `Flask>=3.1.3,<4.0`, `Flask-SQLAlchemy>=3.1.1,<4.0`, `Flask-Login>=0.6.3,<1.0`, `gunicorn>=26.0.0,<27.0`, `PyPDF2>=3.0.1,<4.0`, `python-dotenv>=1.2.2,<2.0`, `google-genai>=2.14.0,<3.0`, `scikit-learn>=1.8.0,<2.0`, `reportlab>=5.0.1,<6.0`, `psycopg2-binary>=2.9.9,<3.0`.
- **Action needed locally:** `psycopg2-binary` is **not installed** in `.venv` yet (required locally because `.env` uses a `postgresql` `DATABASE_URL`).

---

## 7. Security Improvements
- **Fail-closed `SECRET_KEY` in production** (`RENDER`, `SPACE_ID`, or `FLASK_ENV=production`).
- **Disabled direct reset-token exposure & user enumeration** on `/forgot-password` in production.
- **Upload DoS & file-type protection:** 10 MB `MAX_CONTENT_LENGTH` limit with graceful `413` redirect + `.pdf` extension and `%PDF-` magic-header validation.
- **Cookie hardening:** `SESSION_COOKIE_HTTPONLY = True`, `SESSION_COOKIE_SAMESITE = "Lax"`, and `SESSION_COOKIE_SECURE = True` in production.
- **Added `.dockerignore`** to prevent secrets (`.env`), `.venv`, local DBs, and unrelated files from being copied into container images.
- **Git secret hygiene:** Verified `.env` is ignored and untracked, and no API keys/DB URLs exist in source code.

---

## 8. Performance Improvements
- Fixed **N+1 query** on `/interview-history`.
- Eliminated unused `JobDescription` query on every `/view/<id>` request.
- Added composite `(owner_id, created_at)` indexes and `candidate_id` FK index.
- Aligned `render.yaml` Gunicorn config with `--threads 8 --worker-class gthread` for concurrent requests in 1 worker (<512 MB RAM).
- Consolidated 6 `DOMContentLoaded` listeners in `static/script.js` into 1.
- Previously replaced local PyTorch/BERT with batched `gemini-embedding-001` running in parallel with summary generation + `TF-IDF` fallback.

---

## 9. Tests Performed & Results
- **Syntax / bytecode check:** `python -m py_compile main.py test_auth_and_ownership.py` → **Passed**.
- **Unit test suite:** `python -m unittest test_auth_and_ownership.py -v` → **14/14 Passed** (23.7s, isolated `:memory:` DB).
- **Schema & security smoke tests (in-memory SQLite):**
  - `PRAGMA foreign_keys` → **`1` (enabled)**.
  - All 4 new indexes verified present in fresh schema.
  - `MAX_CONTENT_LENGTH == 10 MB`, `SESSION_COOKIE_HTTPONLY == True`, `SESSION_COOKIE_SAMESITE == "Lax"`.
  - `extract_text_from_pdf()` rejected fake `.txt` extension and non-`%PDF-` payload.
- **Local data safety check:** Confirmed `instance/results.db` still contains user `(1, 'mayankphogaat430@gmail.com')` untouched.
- **Note:** Local PostgreSQL connectivity test was not run because `psycopg2-binary` is not installed in `.venv` yet.

---

## 10. Completed Follow-Up Items & Remaining Manual Actions

### Completed in Follow-Up Pass
- **Deleted unused `templates/interview.html`.**
- **Removed unrelated Quantum Computing files** (`build_quantum_practical.py`, `Quantum_Computing_Practical_File.docx`, `tmp/`).
- **Converted `/delete/<int:id>` and `/logout` to `POST`-only**, updated all navbar Logout links and `templates/history.html` trash button to `<form method="POST">`, and added `405` checks in `test_auth_and_ownership.py`.
- **Enabled CSRF protection (`Flask-WTF` `1.3.0`)** across every POST form in all 9 templates (`csrf_token` verified automatically), added `<meta name="csrf-token">` + `X-CSRFToken` header in `static/script.js` for `/api/interview-answer`, and added a clean `CSRFError` handler.
- **Fixed `extract_jd_skills()` and resume skill matching** using word-boundary helper `skill_in_text()` (verified: `"c"` no longer matches `"experience"`/`"c++"`, `"java"` no longer matches `"javascript"`, `"git"` no longer matches `"github"`, `"aws"` no longer matches `"laws"`).
- **Added real email delivery support** in `send_password_reset_email()` using stdlib **Resend API** (`RESEND_API_KEY`) or **SMTP** (`SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM`, `SMTP_USE_TLS`). Always prevents account enumeration when configured.
- **Migrated `PyPDF2` → `pypdf` (`7.4.2`)** in `main.py` and `requirements.txt` (verified `pypdf` loaded, `PyPDF2` not loaded). *(Note: an unrelated global copy of `PyPDF2` exists outside `.venv` in AppData Roaming and was left untouched.)*
- **Applied safe non-destructive indexes to local SQLite (`instance/results.db`)** after saving backup `instance/results.db.bak`. Confirmed existing user `(1, 'mayankphogaat430@gmail.com')` intact.
- **Optimized `static/images/logo.png`**: resized `945×593` → `256×161` transparent PNG, reducing size from **395 KB → 6.8 KB (98.3% smaller)**.
- **Re-verified:** `py_compile` passed, **15/15** unit tests passed (`6.3s`), CSRF missing-token rejection verified (`/login` → `302`, `/api/interview-answer` → `400`), all POST forms across 9 templates verified containing `csrf_token`.

### Remaining Manual Actions (External Config / Credentials)
1. **Supabase PostgreSQL connection error:** Connecting to `DATABASE_URL` (`aws-0-ap-south-1.pooler.supabase.com:6543`) returned `FATAL: (EAUTHQUERY) authentication query failed: connection to database not available`. Check that your Supabase project is unpaused/active and verify the pooler URL/password before applying [migrations_proposed.sql](migrations_proposed.sql) (do **not** drop `ai_interview` or set `NOT NULL` until after inspecting row counts & taking a `pg_dump` backup).
2. **Set `SECRET_KEY`** in `.env` and on Render (required in production).
3. **Configure email provider env vars** on Render (either `RESEND_API_KEY` + `EMAIL_FROM`, or `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM`) to enable live `/forgot-password` emails.
4. **Update `.gitignore` / commit cleanly:** Review `git status` and commit the cleaned repo (local `instance/results.db` and `instance/results.db.bak` are ignored and untracked).
