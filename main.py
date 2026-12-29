import gzip
import hashlib
import json
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from io import BytesIO
from xml.sax.saxutils import escape

from dotenv import load_dotenv
from flask import (
    Flask,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    send_from_directory,
    session as flask_session,
    url_for,
)
from flask_wtf.csrf import CSRFError, CSRFProtect, generate_csrf
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from flask_login import (
    LoginManager,
    UserMixin,
    current_user,
    login_required,
    login_user,
    logout_user,
)
from flask_sqlalchemy import SQLAlchemy
from google import genai
import numpy as np
from pypdf import PdfReader
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
from sqlalchemy import Index, event, func, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import defer, joinedload, load_only
from werkzeug.security import check_password_hash, generate_password_hash


try:
    import psycopg2.extensions
    psycopg2.extensions.register_adapter(np.float32, psycopg2.extensions.Float)
    psycopg2.extensions.register_adapter(np.float64, psycopg2.extensions.Float)
    psycopg2.extensions.register_adapter(np.int32, psycopg2.extensions.AsIs)
    psycopg2.extensions.register_adapter(np.int64, psycopg2.extensions.AsIs)
except Exception:
    pass

app = Flask(__name__)
load_dotenv()

is_production = bool(os.getenv("RENDER") or os.getenv("SPACE_ID") or os.getenv("FLASK_ENV") == "production")
secret_key = os.getenv("SECRET_KEY")
if is_production and not secret_key:
    raise RuntimeError("SECRET_KEY environment variable must be set in production.")
if not secret_key:
    print("WARNING: SECRET_KEY is not set in .env; using a local development fallback key.")
    secret_key = "smart-hire-ai-local-dev-only-key"

app.config["SECRET_KEY"] = secret_key
app.config["MAX_CONTENT_LENGTH"] = 10 * 1024 * 1024  # 10 MB upload cap for 512 MB hosting safety
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = is_production

csrf = CSRFProtect(app)

gemini_key = os.getenv("GEMINI_API_KEY")
client = None
if gemini_key:
    try:
        client = genai.Client(api_key=gemini_key)
    except Exception as e:
        print("Gemini client initialization warning:", e)

EMBEDDING_MODEL = os.getenv("GEMINI_EMBEDDING_MODEL", "gemini-embedding-001")
EMBEDDING_BATCH_SIZE = 50
EMBEDDING_DIMENSIONS = 768
print(f"Semantic matching configured: Gemini ({EMBEDDING_MODEL}) with TF-IDF fallback")

# Database Config (Dynamic: PostgreSQL for Cloud, SQLite for Local)
database_url = os.getenv("DATABASE_URL", "sqlite:///results.db")
if database_url.startswith("postgres://"):
    database_url = database_url.replace("postgres://", "postgresql+psycopg2://", 1)
elif database_url.startswith("postgresql://"):
    database_url = database_url.replace("postgresql://", "postgresql+psycopg2://", 1)

app.config['SQLALCHEMY_DATABASE_URI'] = database_url
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

if database_url.startswith("postgresql"):
    app.config['SQLALCHEMY_ENGINE_OPTIONS'] = {
        'pool_size': 5,
        'max_overflow': 10,
        'pool_pre_ping': True,
        'pool_recycle': 280,
    }

db = SQLAlchemy(app)


@event.listens_for(Engine, "connect")
def _enable_sqlite_foreign_keys(dbapi_connection, connection_record):
    if dbapi_connection.__class__.__module__.startswith("sqlite3"):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


login_manager = LoginManager(app)
login_manager.login_view = "login"
login_manager.login_message = "Please log in to access this page."
login_manager.login_message_category = "info"


class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    email = db.Column(db.String(255), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    resumes = db.relationship("ResumeResult", backref="owner", lazy=True, cascade="all, delete-orphan")
    job_descriptions = db.relationship("JobDescription", backref="owner", lazy=True, cascade="all, delete-orphan")
    interview_sessions = db.relationship("InterviewSession", backref="owner", lazy=True, cascade="all, delete-orphan")


# Short in-memory user cache (60s TTL) to skip redundant cross-region DB lookups on every page click
_user_cache = {}
_USER_CACHE_TTL = 60


class _CachedUser(UserMixin):
    __slots__ = ("id", "name", "email")

    def __init__(self, user_id, name, email):
        self.id = user_id
        self.name = name
        self.email = email


def invalidate_user_cache(user_id):
    _user_cache.pop(int(user_id), None)


@login_manager.user_loader
def load_user(user_id):
    try:
        uid = int(user_id)
    except (TypeError, ValueError):
        return None
    now = time.monotonic()
    cached = _user_cache.get(uid)
    if cached and (now - cached[1]) < _USER_CACHE_TTL:
        return cached[0]
    row = db.session.query(User.id, User.name, User.email).filter_by(id=uid).first()
    if not row:
        _user_cache.pop(uid, None)
        return None
    user_obj = _CachedUser(row.id, row.name, row.email)
    if len(_user_cache) > 500:
        _user_cache.clear()
    _user_cache[uid] = (user_obj, now)
    return user_obj


# Database Tables
class ResumeResult(db.Model):
    __table_args__ = (
        Index("ix_resume_result_owner_created", "owner_id", "created_at"),
    )

    id = db.Column(db.Integer, primary_key=True)

    candidate_name = db.Column(db.String(100))
    filename = db.Column(db.String(200))

    match_score = db.Column(db.Float)
    ats_score = db.Column(db.Float)

    matched_skills = db.Column(db.Text)
    missing_skills = db.Column(db.Text)

    resume_summary = db.Column(db.Text)
    recommendation = db.Column(db.String(50))
    resume_text = db.Column(db.Text)
    ai_interview = db.Column(db.Text)  # Legacy column preserved pending manual migration review
    owner_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True, index=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class JobDescription(db.Model):
    __table_args__ = (
        Index("ix_job_description_owner_created", "owner_id", "created_at"),
    )

    id = db.Column(db.Integer, primary_key=True)

    job_description = db.Column(db.Text)
    owner_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True, index=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class InterviewSession(db.Model):
    __table_args__ = (
        Index("ix_interview_session_owner_created", "owner_id", "created_at"),
    )

    id = db.Column(db.Integer, primary_key=True)
    candidate_id = db.Column(db.Integer, db.ForeignKey("resume_result.id"), nullable=False, index=True)
    questions = db.Column(db.Text, nullable=False)
    answers = db.Column(db.Text, nullable=False)
    owner_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True, index=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    candidate = db.relationship("ResumeResult", backref=db.backref("candidate_interview_sessions", cascade="all, delete-orphan"))


with app.app_context():
    try:
        db.create_all()
        inspector = inspect(db.engine)
        for table_name in ("resume_result", "job_description", "interview_session"):
            if inspector.has_table(table_name):
                columns = {col["name"] for col in inspector.get_columns(table_name)}
                if "owner_id" not in columns:
                    db.session.execute(text(f"ALTER TABLE {table_name} ADD COLUMN owner_id INTEGER"))
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        print("Database startup notice:", e)


@app.teardown_appcontext
def shutdown_session(exception=None):
    if exception:
        db.session.rollback()
    db.session.remove()


@app.after_request
def add_cache_headers(response):
    if request.path.startswith('/static/'):
        response.headers['Cache-Control'] = 'public, max-age=31536000, immutable'
    # Lightweight gzip compression for HTML/JSON/CSS/JS responses to speed up page loads
    if (
        response.status_code == 200
        and not response.direct_passthrough
        and "Content-Encoding" not in response.headers
        and "gzip" in request.headers.get("Accept-Encoding", "")
        and response.mimetype in ("text/html", "application/json", "text/css", "application/javascript")
    ):
        data = response.get_data()
        if len(data) > 512:
            compressed = gzip.compress(data, compresslevel=6)
            response.set_data(compressed)
            response.headers["Content-Encoding"] = "gzip"
            response.headers["Content-Length"] = str(len(compressed))
            response.headers["Vary"] = "Accept-Encoding"
    return response


@app.url_defaults
def add_static_version(endpoint, values):
    """Automatically append ?v=<mtime> to static URLs so CSS/JS updates show immediately on live deploys."""
    if endpoint == "static":
        filename = values.get("filename")
        if filename and "v" not in values:
            file_path = os.path.join(app.static_folder, filename)
            try:
                values["v"] = int(os.stat(file_path).st_mtime)
            except OSError:
                pass


@app.context_processor
def inject_current_year():
    return {"current_year": datetime.utcnow().year}


@app.errorhandler(413)
def request_entity_too_large(error):
    flash("Uploaded files are too large. Maximum total upload size is 10 MB.", "danger")
    return redirect(url_for("index"))


@app.errorhandler(CSRFError)
def handle_csrf_error(error):
    if request.path.startswith("/api/"):
        return jsonify({"error": "Security token missing or expired. Please refresh the page and try again."}), 400
    flash("Your session form expired. Please try again.", "warning")
    return redirect(request.referrer or url_for("login"))


# Helper function for safe redirect URLs
def is_safe_url(target):
    if not target:
        return False
    return target.startswith("/") and not target.startswith("//") and not target.startswith("/\\")


def get_reset_serializer():
    return URLSafeTimedSerializer(app.config["SECRET_KEY"])


def generate_reset_token(email):
    serializer = get_reset_serializer()
    return serializer.dumps(email, salt="smart-hire-password-reset")


def verify_reset_token(token, expiration=3600):
    serializer = get_reset_serializer()
    try:
        email = serializer.loads(token, salt="smart-hire-password-reset", max_age=expiration)
        return email
    except (SignatureExpired, BadSignature, Exception):
        return None


# Skills List
skills_list = [
    "python", "java", "c++", "c", "javascript", "html", "css",
    "react", "node.js", "flask", "django", "fastapi",
    "sql", "mysql", "postgresql", "mongodb",
    "machine learning", "deep learning", "data science",
    "artificial intelligence", "nlp", "computer vision",
    "pandas", "numpy", "scikit-learn", "tensorflow", "pytorch",
    "git", "github", "docker", "kubernetes",
    "aws", "azure", "gcp",
    "power bi", "excel", "tableau",
    "linux", "rest api"
]


def skill_in_text(skill, text_lower):
    """Match a skill using safe boundaries so 'c' won't match 'experience' or 'c++', and 'java' won't match 'javascript'."""
    pattern = rf"(?<![a-z0-9+#.]){re.escape(skill.lower())}(?![a-z0-9+#])"
    return bool(re.search(pattern, text_lower))


# Extract required skills from Job Description
def extract_jd_skills(job_description):
    jd_text = job_description.lower()
    return [skill for skill in skills_list if skill_in_text(skill, jd_text)]


# Function to Extract Text from PDF
def extract_text_from_pdf(file):
    try:
        filename = (file.filename or "").lower()
        if not filename.endswith(".pdf"):
            return ""
        header = file.stream.read(5)
        file.stream.seek(0)
        if header != b"%PDF-":
            return ""
        reader = PdfReader(file)
        text = ""
        for page in reader.pages[:4]:
            page_text = page.extract_text()
            if page_text:
                text += page_text + "\n"
        return text
    except Exception as e:
        print("PDF extraction error:", e)
        return ""


def parse_resume_summary(summary_text):
    """Parse raw or markdown-formatted AI summaries into clean structured label/value items."""
    raw_text = (summary_text or "").strip()
    if not raw_text:
        return [{"label": None, "value": "Summary unavailable."}]

    items = []
    for raw_line in raw_text.splitlines():
        line = raw_line.strip()
        if not line:
            continue

        # Remove leading markdown/list bullet markers (e.g. "- ", "* ", "• ", "1. ")
        line = re.sub(r"^(?:[-*•]+|\d+[.)])\s*", "", line).strip()
        # Strip markdown bold/italic wrappers cleanly
        line = re.sub(r"\*\*(.+?)\*\*", r"\1", line)
        line = re.sub(r"__(.+?)__", r"\1", line)
        line = line.replace("**", "").replace("__", "").strip()
        # Remove stray leading single asterisk bullet left after stripping
        line = re.sub(r"^\*\s+", "", line).strip()

        if not line:
            continue

        # Skip generic LLM filler intro lines like "Here is a concise HR recruiter summary for ..."
        lower = line.lower()
        if lower.endswith(":") and (
            lower.startswith("here is")
            or lower.startswith("here's")
            or "recruiter summary" in lower
            or "candidate summary" in lower
            or "resume summary" in lower
        ):
            continue

        # Extract structured "Label: Value" rows (short labels only)
        match = re.match(r"^([A-Za-z][A-Za-z0-9 /&_-]{1,28}):\s*(.+)$", line)
        if match:
            label = match.group(1).strip().strip("*")
            value = match.group(2).strip()
            items.append({"label": label, "value": value})
        else:
            items.append({"label": None, "value": line})

    return items or [{"label": None, "value": "Summary unavailable."}]


def parse_skills_list(skills_text):
    """Split a comma-separated skills string into a clean list."""
    if not skills_text:
        return []
    return [skill.strip() for skill in skills_text.split(",") if skill.strip()]


def build_candidate_report(candidate):
    """Create a clean, structured downloadable PDF screening report for one candidate."""
    buffer = BytesIO()
    margin = 44
    content_width = A4[0] - (2 * margin)
    document = SimpleDocTemplate(
        buffer, pagesize=A4, rightMargin=margin, leftMargin=margin, topMargin=margin, bottomMargin=margin
    )
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(
        name="ReportTitle", parent=styles["Title"], fontSize=22, leading=26,
        textColor=colors.HexColor("#1D4ED8"), alignment=0, spaceAfter=2
    ))
    styles.add(ParagraphStyle(
        name="ReportSubtitle", parent=styles["Normal"], fontSize=12, leading=16,
        textColor=colors.HexColor("#475569"), spaceAfter=12
    ))
    styles.add(ParagraphStyle(
        name="SectionTitle", parent=styles["Heading2"], fontSize=13, leading=17,
        textColor=colors.HexColor("#1E3A8A"), spaceBefore=16, spaceAfter=8
    ))
    styles.add(ParagraphStyle(
        name="MetaLabel", parent=styles["Normal"], fontSize=9.5, leading=13,
        textColor=colors.HexColor("#475569"), fontName="Helvetica-Bold"
    ))
    styles.add(ParagraphStyle(
        name="MetaValue", parent=styles["Normal"], fontSize=9.5, leading=13,
        textColor=colors.HexColor("#0F172A")
    ))
    styles.add(ParagraphStyle(
        name="SummaryLabel", parent=styles["Normal"], fontSize=9.5, leading=14,
        textColor=colors.HexColor("#1E3A8A"), fontName="Helvetica-Bold"
    ))
    styles.add(ParagraphStyle(
        name="SummaryValue", parent=styles["Normal"], fontSize=9.5, leading=14,
        textColor=colors.HexColor("#1E293B")
    ))

    story = [
        Paragraph("Smart-Hire AI", styles["ReportTitle"]),
        Paragraph("Candidate Screening Report", styles["ReportSubtitle"]),
    ]

    meta_table = Table([
        [Paragraph("Candidate", styles["MetaLabel"]), Paragraph(escape(candidate.candidate_name or "N/A"), styles["MetaValue"])],
        [Paragraph("Resume File", styles["MetaLabel"]), Paragraph(escape(candidate.filename or "N/A"), styles["MetaValue"])],
        [Paragraph("Generated", styles["MetaLabel"]), Paragraph(candidate.created_at.strftime("%d %b %Y, %I:%M %p"), styles["MetaValue"])],
    ], colWidths=[1.35 * inch, content_width - 1.35 * inch])
    meta_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F8FAFC")),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#E2E8F0")),
        ("LINEBEFORE", (0, 0), (0, -1), 3, colors.HexColor("#1D4ED8")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 10),
        ("RIGHTPADDING", (0, 0), (-1, -1), 10),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    story.extend([meta_table, Spacer(1, 14)])

    is_selected = (candidate.recommendation or "").strip().lower() == "selected"
    rec_bg = colors.HexColor("#DCFCE7") if is_selected else colors.HexColor("#FEE2E2")
    rec_fg = colors.HexColor("#166534") if is_selected else colors.HexColor("#991B1B")

    score_col = content_width / 3
    score_table = Table([
        ["Match Score", "ATS Score", "Recommendation"],
        [f"{candidate.match_score:.3f}%", f"{candidate.ats_score:.3f}%", candidate.recommendation or "N/A"]
    ], colWidths=[score_col, score_col, score_col])
    score_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1D4ED8")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, 0), 10),
        ("FONTSIZE", (0, 1), (-1, 1), 11),
        ("FONTNAME", (0, 1), (-1, 1), "Helvetica-Bold"),
        ("TEXTCOLOR", (0, 1), (1, 1), colors.HexColor("#0F172A")),
        ("TEXTCOLOR", (2, 1), (2, 1), rec_fg),
        ("BACKGROUND", (0, 1), (1, 1), colors.HexColor("#EFF6FF")),
        ("BACKGROUND", (2, 1), (2, 1), rec_bg),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
        ("TOPPADDING", (0, 0), (-1, -1), 9),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 9),
    ]))
    story.append(score_table)

    # Structured AI Resume Summary table
    story.append(Paragraph("AI Resume Summary", styles["SectionTitle"]))
    summary_items = parse_resume_summary(candidate.resume_summary)
    labeled_items = [item for item in summary_items if item["label"]]
    if labeled_items:
        summary_rows = []
        for item in summary_items:
            if item["label"]:
                summary_rows.append([
                    Paragraph(escape(item["label"]), styles["SummaryLabel"]),
                    Paragraph(escape(item["value"]), styles["SummaryValue"]),
                ])
            else:
                summary_rows.append([
                    Paragraph("Note", styles["SummaryLabel"]),
                    Paragraph(escape(item["value"]), styles["SummaryValue"]),
                ])
        summary_table = Table(
            summary_rows,
            colWidths=[1.45 * inch, content_width - 1.45 * inch]
        )
        summary_style = [
            ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#E2E8F0")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 10),
            ("RIGHTPADDING", (0, 0), (-1, -1), 10),
            ("TOPPADDING", (0, 0), (-1, -1), 8),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
            ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#EFF6FF")),
        ]
        for row_idx in range(len(summary_rows)):
            row_bg = colors.white if row_idx % 2 == 0 else colors.HexColor("#F8FAFC")
            summary_style.append(("BACKGROUND", (1, row_idx), (1, row_idx), row_bg))
        summary_table.setStyle(TableStyle(summary_style))
        story.append(summary_table)
    else:
        for item in summary_items:
            story.append(Paragraph(escape(item["value"]), styles["SummaryValue"]))

    # Matched & Missing Skills structured boxes
    matched_list = parse_skills_list(candidate.matched_skills)
    missing_list = parse_skills_list(candidate.missing_skills)
    matched_text = ", ".join(matched_list) if matched_list else "No matched skills found."
    missing_text = ", ".join(missing_list) if missing_list else "No missing skills found."

    story.append(Paragraph("Matched Skills", styles["SectionTitle"]))
    matched_box = Table([[Paragraph(escape(matched_text), styles["SummaryValue"])]], colWidths=[content_width])
    matched_box.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F0FDF4")),
        ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#86EFAC")),
        ("LINEBEFORE", (0, 0), (0, -1), 3, colors.HexColor("#16A34A")),
        ("LEFTPADDING", (0, 0), (-1, -1), 10),
        ("RIGHTPADDING", (0, 0), (-1, -1), 10),
        ("TOPPADDING", (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
    ]))
    story.append(matched_box)

    story.append(Paragraph("Missing Skills", styles["SectionTitle"]))
    missing_box = Table([[Paragraph(escape(missing_text), styles["SummaryValue"])]], colWidths=[content_width])
    missing_box.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#FEF2F2")),
        ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#FCA5A5")),
        ("LINEBEFORE", (0, 0), (0, -1), 3, colors.HexColor("#DC2626")),
        ("LEFTPADDING", (0, 0), (-1, -1), 10),
        ("RIGHTPADDING", (0, 0), (-1, -1), 10),
        ("TOPPADDING", (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
    ]))
    story.append(missing_box)

    document.build(story)
    buffer.seek(0)
    return buffer


def compute_similarity_scores(resume_texts, job_description):
    """Compute resume-to-JD similarity scores (0-100) using batched Gemini embeddings with TF-IDF fallback."""
    if not resume_texts:
        return []

    if client:
        try:
            all_vectors = []
            # Single batched API call for normal uploads (resumes + JD); chunked for very large batches
            if len(resume_texts) + 1 <= EMBEDDING_BATCH_SIZE:
                contents = [*resume_texts, job_description]
                response = client.models.embed_content(
                    model=EMBEDDING_MODEL,
                    contents=contents,
                    config={"output_dimensionality": EMBEDDING_DIMENSIONS},
                )
                if response and response.embeddings and len(response.embeddings) == len(contents):
                    all_vectors = [emb.values for emb in response.embeddings]
                    resume_vectors = np.array(all_vectors[:-1], dtype=np.float32)
                    jd_vector = np.array(all_vectors[-1:], dtype=np.float32)
                else:
                    raise ValueError("Incomplete embedding response from Gemini API.")
            else:
                jd_response = client.models.embed_content(
                    model=EMBEDDING_MODEL,
                    contents=[job_description],
                    config={"output_dimensionality": EMBEDDING_DIMENSIONS},
                )
                if not (jd_response and jd_response.embeddings and len(jd_response.embeddings) == 1):
                    raise ValueError("Incomplete JD embedding response from Gemini API.")
                jd_vector = np.array([jd_response.embeddings[0].values], dtype=np.float32)

                for start in range(0, len(resume_texts), EMBEDDING_BATCH_SIZE):
                    batch = resume_texts[start:start + EMBEDDING_BATCH_SIZE]
                    batch_response = client.models.embed_content(
                        model=EMBEDDING_MODEL,
                        contents=batch,
                        config={"output_dimensionality": EMBEDDING_DIMENSIONS},
                    )
                    if not (batch_response and batch_response.embeddings and len(batch_response.embeddings) == len(batch)):
                        raise ValueError("Incomplete batch embedding response from Gemini API.")
                    all_vectors.extend(emb.values for emb in batch_response.embeddings)
                resume_vectors = np.array(all_vectors, dtype=np.float32)

            similarities = cosine_similarity(resume_vectors, jd_vector).flatten()
            return [float(round(max(0.0, min(1.0, float(sim))) * 100, 3)) for sim in similarities]
        except Exception as e:
            print("Gemini embeddings unavailable, falling back to TF-IDF:", e)

    # Lightweight local fallback if Gemini API key is missing, timed out, or rate-limited
    try:
        vectorizer = TfidfVectorizer(stop_words="english", ngram_range=(1, 2), sublinear_tf=True)
        tfidf_matrix = vectorizer.fit_transform([*resume_texts, job_description])
        similarities = cosine_similarity(tfidf_matrix[:-1], tfidf_matrix[-1:]).flatten()
        return [float(round(max(0.0, min(1.0, float(sim))) * 100, 3)) for sim in similarities]
    except ValueError:
        return [0.0 for _ in resume_texts]


def generate_resume_summary(resume_text):
    if not client:
        return "AI summary is temporarily unavailable (Gemini API key not configured)."

    prompt = f"""You are an HR Recruiter. Summarize this candidate in EXACTLY 4 plain-text lines.
Do NOT include any intro sentence, bullet symbols, or markdown asterisks (**).
Use this exact format:
Role: <concise role/profile>
Experience: <1 concise sentence>
Top Skills: <comma-separated top skills>
Recommendation: <1 concise sentence>

Resume:
{resume_text[:1000]}"""

    # Ultra-fast models only (sub-1.5s execution, no slow thinking models)
    for model_name in ["gemini-3.5-flash-lite", "gemini-3.5-flash"]:
        try:
            response = client.models.generate_content(
                model=model_name,
                contents=prompt,
                config={"max_output_tokens": 220, "temperature": 0.2}
            )
            if response and response.text:
                return response.text.strip()
        except Exception:
            continue

    return "AI summary is temporarily unavailable."


_interview_cache = {}


def _parse_json_array(raw_text):
    """Parse a JSON array/object from Gemini output even if wrapped in code fences or extra text."""
    raw = (raw_text or "").strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```(?:json)?\s*", "", raw)
        raw = re.sub(r"\s*```$", "", raw)
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        start = raw.find("[")
        end = raw.rfind("]")
        if start != -1 and end > start:
            return json.loads(raw[start:end + 1])
        raise


def _generate_interview_answers_batch(resume_text, questions, job_description=""):
    safe_resume = (resume_text or "")[:1500]
    safe_jd = (job_description or "")[:800]
    numbered_questions = "\n".join(
        f"{number}. {question}"
        for number, question in enumerate(questions, start=1)
    )
    prompt = f"""You are an AI recruitment assistant. Answer every recruiter question using candidate resume AND job description.
Keep answers concise (1-2 short sentences per question).

Job Description:
{safe_jd}

Candidate Resume:
{safe_resume}

Recruiter Questions:
{numbered_questions}

Return ONLY a JSON array of objects with keys: "question", "answer", "evidence", "status" (status must be matched, partial, or missing)."""

    max_tokens = min(4096, max(1024, len(questions) * 260))

    # Fallback across multiple fast flash-lite/flash models so transient 429/503 spikes don't fail requests
    for model_name in ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-2.5-flash-lite", "gemini-3.5-flash"]:
        try:
            response = client.models.generate_content(
                model=model_name,
                contents=prompt,
                config={
                    "response_mime_type": "application/json",
                    "max_output_tokens": max_tokens,
                    "temperature": 0.1
                }
            )
            if response and response.text:
                data = _parse_json_array(response.text)
                if isinstance(data, dict):
                    data = [data]

                if isinstance(data, list) and len(data) > 0:
                    final_answers = []
                    for idx, q in enumerate(questions):
                        if idx < len(data) and isinstance(data[idx], dict):
                            status_val = str(data[idx].get("status") or "missing").strip().lower()
                            if status_val not in ("matched", "partial", "missing"):
                                status_val = "missing"
                            final_answers.append({
                                "question": data[idx].get("question") or q,
                                "answer": data[idx].get("answer") or "Not mentioned in the resume.",
                                "evidence": data[idx].get("evidence") or "No supporting evidence found.",
                                "status": status_val
                            })
                        else:
                            final_answers.append({
                                "question": q,
                                "answer": "Not mentioned in the resume.",
                                "evidence": "No supporting evidence found.",
                                "status": "missing"
                            })
                    return final_answers
        except Exception as e:
            print(f"Interview answer generation warning ({model_name}):", e)
            continue

    return [{
        "question": question,
        "answer": "AI answer is temporarily unavailable for this question.",
        "evidence": "Please try again.",
        "status": "missing"
    } for question in questions]


def generate_interview_answers(resume_text, questions, job_description=""):
    """Answer submitted questions with dynamic token scaling, chunking, and in-memory caching."""
    if not client:
        return [{
            "question": question,
            "answer": "AI answer is temporarily unavailable (Gemini API key not configured).",
            "evidence": "Please configure GEMINI_API_KEY.",
            "status": "missing"
        } for question in questions]

    safe_resume = resume_text or ""
    safe_jd = job_description or ""

    # In-memory cache check for instant response (<20ms)
    cache_key = hashlib.md5(
        f"{safe_resume[:300]}_{safe_jd[:150]}_{'|'.join(questions)}".encode()
    ).hexdigest()
    if cache_key in _interview_cache:
        return _interview_cache[cache_key]

    # Chunk large question lists (max 8 per API call) so JSON output is never truncated
    batch_size = 8
    all_answers = []
    for start in range(0, len(questions), batch_size):
        batch = questions[start:start + batch_size]
        all_answers.extend(_generate_interview_answers_batch(safe_resume, batch, safe_jd))

    if all_answers and not all(a["evidence"] == "Please try again." for a in all_answers):
        if len(_interview_cache) > 200:
            _interview_cache.clear()
        _interview_cache[cache_key] = all_answers

    return all_answers




def is_valid_interview_question(text_q):
    """Require an actual interview-style question instead of arbitrary text."""
    normalized = re.sub(r"\s+", " ", text_q).strip()
    question_starters = (
        "what", "why", "when", "where", "who", "which", "how", "is ", "are ",
        "does", "do ", "can", "could", "would", "should", "will", "has", "have",
        "explain", "describe", "compare", "evaluate", "assess", "identify", "list",
        "kya", "kyu", "kaise", "batao", "samjhao"
    )
    return (
        len(normalized) >= 8
        and any(character.isalpha() for character in normalized)
        and ("?" in normalized or normalized.lower().startswith(question_starters))
    )


# ================= AUTHENTICATION ROUTES =================

def is_ajax_request():
    return request.headers.get("X-Requested-With") == "fetch" or request.accept_mimetypes.best == "application/json"


def claim_guest_session_data(user_id):
    """Attach resumes/JD created during this browser's guest session to the newly signed-in user."""
    guest_ids = [int(i) for i in flask_session.get("guest_report_ids", []) if str(i).isdigit()]
    guest_jd_id = flask_session.get("guest_jd_id")
    changed = False
    if guest_ids:
        ResumeResult.query.filter(
            ResumeResult.id.in_(guest_ids),
            ResumeResult.owner_id.is_(None)
        ).update({ResumeResult.owner_id: user_id}, synchronize_session=False)
        changed = True
    if guest_jd_id:
        JobDescription.query.filter(
            JobDescription.id == guest_jd_id,
            JobDescription.owner_id.is_(None)
        ).update({JobDescription.owner_id: user_id}, synchronize_session=False)
        changed = True
    if changed:
        db.session.commit()
    flask_session.pop("guest_report_ids", None)
    flask_session.pop("guest_jd_id", None)
    flask_session.pop("guest_interview_used", None)
    flask_session.pop("guest_questions_used", None)


GUEST_INTERVIEW_LIMIT = 10


@app.route("/register", methods=["GET", "POST"])
def register():
    if current_user.is_authenticated:
        if is_ajax_request():
            return jsonify({"ok": True, "user": {"name": current_user.name}, "csrf_token": generate_csrf()})
        return redirect(url_for("index"))

    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")
        ajax = is_ajax_request()

        if not name:
            if ajax:
                return jsonify({"ok": False, "error": "Full name is required."}), 400
            flash("Full name is required.", "danger")
            return render_template("register.html", name=name, email=email)

        if not email or not re.match(r"^[^@]+@[^@]+\.[^@]+$", email):
            if ajax:
                return jsonify({"ok": False, "error": "Please enter a valid email address."}), 400
            flash("Please enter a valid email address.", "danger")
            return render_template("register.html", name=name, email=email)

        if len(password) < 6:
            if ajax:
                return jsonify({"ok": False, "error": "Password must be at least 6 characters long."}), 400
            flash("Password must be at least 6 characters long.", "danger")
            return render_template("register.html", name=name, email=email)

        if password != confirm_password:
            if ajax:
                return jsonify({"ok": False, "error": "Passwords do not match."}), 400
            flash("Passwords do not match.", "danger")
            return render_template("register.html", name=name, email=email)

        existing_user = User.query.filter(func.lower(User.email) == email).first()
        if existing_user:
            if ajax:
                return jsonify({"ok": False, "error": "An account with this email already exists. Please sign in instead."}), 409
            flash("An account with this email already exists. Please log in.", "warning")
            return redirect(url_for("login"))

        user = User(
            name=name,
            email=email,
            password_hash=generate_password_hash(password)
        )
        db.session.add(user)
        db.session.commit()

        login_user(user)
        claim_guest_session_data(user.id)
        if ajax:
            return jsonify({"ok": True, "user": {"name": user.name}, "csrf_token": generate_csrf()})
        flash(f"Welcome to Smart-Hire AI, {user.name}! Your account is ready.", "success")
        return redirect(url_for("index"))

    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        if is_ajax_request():
            return jsonify({"ok": True, "user": {"name": current_user.name}, "csrf_token": generate_csrf()})
        return redirect(url_for("index"))

    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        remember = bool(request.form.get("remember"))
        ajax = is_ajax_request()

        if not email or not password:
            if ajax:
                return jsonify({"ok": False, "error": "Please provide both email and password."}), 400
            flash("Please provide both email and password.", "danger")
            return render_template("login.html", email=email)

        user = User.query.filter(func.lower(User.email) == email).first()
        if user and check_password_hash(user.password_hash, password):
            invalidate_user_cache(user.id)
            login_user(user, remember=remember)
            claim_guest_session_data(user.id)
            if ajax:
                return jsonify({"ok": True, "user": {"name": user.name}, "csrf_token": generate_csrf()})
            flash(f"Welcome back, {user.name}!", "success")
            next_url = request.args.get("next")
            if next_url and is_safe_url(next_url):
                return redirect(next_url)
            return redirect(url_for("index"))
        else:
            if ajax:
                return jsonify({"ok": False, "error": "Invalid email or password. Please try again."}), 401
            flash("Invalid email or password. Please try again.", "danger")
            return render_template("login.html", email=email)

    return render_template("login.html")


@app.route("/logout", methods=["POST"])
@login_required
def logout():
    invalidate_user_cache(current_user.id)
    logout_user()
    flash("You have been signed out successfully.", "info")
    return redirect(url_for("login"))


@app.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    if current_user.is_authenticated:
        return redirect(url_for("index"))

    reset_url = None
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        if not email or not re.match(r"^[^@]+@[^@]+\.[^@]+$", email):
            flash("Please enter a valid email address.", "danger")
            return render_template("forgot_password.html", email=email)

        user = User.query.filter(func.lower(User.email) == email).first()
        if user:
            token = generate_reset_token(user.email)
            reset_url = url_for("reset_password", token=token)
            flash("Password reset link has been generated! Use the link below to set a new password.", "success")
        else:
            flash("No account found with this email address. Please check your email or register.", "warning")

        return render_template("forgot_password.html", email=email, reset_url=reset_url)

    return render_template("forgot_password.html")


@app.route("/reset-password/<token>", methods=["GET", "POST"])
def reset_password(token):
    if current_user.is_authenticated:
        return redirect(url_for("index"))

    email = verify_reset_token(token)
    if not email:
        flash("The password reset link is invalid or has expired. Please request a new one.", "danger")
        return redirect(url_for("forgot_password"))

    user = User.query.filter(func.lower(User.email) == email.lower()).first()
    if not user:
        flash("User account not found. Please register or try again.", "danger")
        return redirect(url_for("forgot_password"))

    if request.method == "POST":
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if len(password) < 6:
            flash("Password must be at least 6 characters long.", "danger")
            return render_template("reset_password.html", token=token, email=email)

        if password != confirm_password:
            flash("Passwords do not match.", "danger")
            return render_template("reset_password.html", token=token, email=email)

        user.password_hash = generate_password_hash(password)
        db.session.add(user)
        db.session.commit()

        invalidate_user_cache(user.id)
        login_user(user)
        flash("Your password has been successfully reset! You are now signed in.", "success")
        return redirect(url_for("index"))

    return render_template("reset_password.html", token=token, email=email)


# ================= MAIN APPLICATION ROUTES =================

@app.route("/", methods=["GET", "POST"])
def index():
    results = []
    is_guest = not current_user.is_authenticated

    if request.method == "POST":
        try:
            resume_files = [f for f in request.files.getlist("resume") if f and f.filename]
            job_description = request.form.get("job_description", "").strip()

            if not job_description:
                flash("Please enter a job description to screen resumes against.", "danger")
                if is_guest:
                    guest_ids = flask_session.get("guest_report_ids", [])
                    candidates = ResumeResult.query.options(
                        defer(ResumeResult.resume_text),
                        defer(ResumeResult.ai_interview)
                    ).filter(ResumeResult.id.in_(guest_ids), ResumeResult.owner_id.is_(None)).order_by(ResumeResult.created_at.desc()).limit(25).all() if guest_ids else []
                else:
                    candidates = ResumeResult.query.options(
                        defer(ResumeResult.resume_text),
                        defer(ResumeResult.ai_interview)
                    ).filter_by(owner_id=current_user.id).order_by(ResumeResult.created_at.desc()).limit(25).all()
                return render_template("index.html", results=results, candidates=candidates)

            owner_id = None if is_guest else current_user.id
            jd = JobDescription(
                job_description=job_description,
                owner_id=owner_id
            )
            db.session.add(jd)
            db.session.commit()
            if is_guest:
                flask_session["guest_jd_id"] = jd.id
            jd_skills = extract_jd_skills(job_description)

            resume_texts = []
            file_names = []

            # Extract text from all resumes (fast capped extraction)
            for file in resume_files:
                if not file or not file.filename:
                    continue
                resume_text = extract_text_from_pdf(file)
                if resume_text and resume_text.strip():
                    print(f"Processing: {file.filename}")
                    resume_texts.append(resume_text[:2500])
                    file_names.append(file.filename)

            if not resume_texts:
                flash("No readable text found in the uploaded resume(s). Please upload text-based PDFs.", "warning")
            else:
                # Run batched semantic similarity and Gemini summaries in parallel for minimum latency
                with ThreadPoolExecutor(max_workers=min(len(resume_texts) + 1, 5)) as executor:
                    scores_future = executor.submit(compute_similarity_scores, resume_texts, job_description)
                    summary_futures = [executor.submit(generate_resume_summary, text) for text in resume_texts]
                    similarity_scores = scores_future.result()
                    summaries = [future.result() for future in summary_futures]

                resume_objects = []
                scores = []
                ats_scores = []
                matched_skills_list = []
                missing_skills_list = []

                # Process each resume
                for i, score in enumerate(similarity_scores):
                    resume_text_lower = resume_texts[i].lower()

                    matched_skills = [
                        skill for skill in jd_skills
                        if skill_in_text(skill, resume_text_lower)
                    ]

                    missing_skills = [
                        skill for skill in jd_skills
                        if skill not in matched_skills
                    ]
                    ats_score = float(round((score * 0.7) + (len(matched_skills) * 3), 3))
                    if ats_score > 100.0:
                        ats_score = 100.0

                    scores.append(score)
                    ats_scores.append(ats_score)
                    matched_skills_list.append(matched_skills)
                    missing_skills_list.append(missing_skills)

                    resume_result = ResumeResult(
                        candidate_name=file_names[i].replace(".pdf", ""),
                        filename=file_names[i],
                        match_score=score,
                        ats_score=ats_score,
                        matched_skills=", ".join(matched_skills),
                        missing_skills=", ".join(missing_skills),
                        resume_summary=summaries[i],
                        resume_text=resume_texts[i],
                        recommendation="Selected" if score >= 75 else "Rejected",
                        owner_id=owner_id
                    )

                    db.session.add(resume_result)
                    resume_objects.append(resume_result)

                # Single bulk database commit for maximum speed
                db.session.commit()

                if is_guest:
                    existing_ids = list(flask_session.get("guest_report_ids", []))
                    existing_ids.extend(rr.id for rr in resume_objects)
                    # Keep the newest 25 IDs so the signed session cookie stays compact
                    flask_session["guest_report_ids"] = existing_ids[-25:]

                for i, rr in enumerate(resume_objects):
                    results.append((
                        file_names[i],
                        scores[i],
                        ats_scores[i],
                        matched_skills_list[i],
                        missing_skills_list[i],
                        rr.id
                    ))

                # Sort by score descending
                results.sort(key=lambda x: x[1], reverse=True)
                print("Analysis completed successfully in batch!")

        except Exception as e:
            db.session.rollback()
            results = []
            print("Error in resume analysis POST handler:", e)
            flash(f"Error processing resumes: {e}", "danger")

    if is_guest:
        guest_ids = flask_session.get("guest_report_ids", [])
        candidates = ResumeResult.query.options(
            load_only(ResumeResult.id, ResumeResult.candidate_name, ResumeResult.ats_score, ResumeResult.created_at)
        ).filter(ResumeResult.id.in_(guest_ids), ResumeResult.owner_id.is_(None)).order_by(ResumeResult.created_at.desc()).limit(25).all() if guest_ids else []
        guest_remaining = max(0, GUEST_INTERVIEW_LIMIT - int(flask_session.get("guest_questions_used", 0)))
    else:
        candidates = ResumeResult.query.options(
            load_only(ResumeResult.id, ResumeResult.candidate_name, ResumeResult.ats_score, ResumeResult.created_at)
        ).filter_by(owner_id=current_user.id).order_by(ResumeResult.created_at.desc()).limit(25).all()
        guest_remaining = None
    return render_template("index.html", results=results, candidates=candidates, guest_remaining=guest_remaining)


@app.route("/api/interview-answer", methods=["POST"])
def interview_answer():
    is_guest = not current_user.is_authenticated
    used_count = int(flask_session.get("guest_questions_used", 0)) if is_guest else 0
    remaining_before = max(0, GUEST_INTERVIEW_LIMIT - used_count) if is_guest else None

    if is_guest and remaining_before <= 0:
        return jsonify({
            "error": f"You've used all {GUEST_INTERVIEW_LIMIT} free guest interview questions. Please sign in or create an account to continue.",
            "auth_required": True,
            "guest_remaining": 0,
        }), 401

    payload = request.get_json(silent=True) or {}
    candidate_id = payload.get("candidate_id")
    raw_questions = payload.get("questions") or []

    if isinstance(raw_questions, str):
        raw_questions = raw_questions.splitlines()
    questions = [str(question).strip() for question in raw_questions if str(question).strip()]

    if not candidate_id or not questions:
        return jsonify({"error": "Please select a candidate and enter at least one question."}), 400

    if is_guest and len(questions) > remaining_before:
        word = "question" if remaining_before == 1 else "questions"
        return jsonify({
            "error": f"You have {remaining_before} free guest interview {word} left (out of {GUEST_INTERVIEW_LIMIT}). Submit fewer questions or sign in for unlimited questions.",
            "guest_remaining": remaining_before,
        }), 400

    invalid_questions = [question for question in questions if not is_valid_interview_question(question)]
    if invalid_questions:
        return jsonify({
            "error": "Only interview questions are allowed. Add a question mark or begin with words like What, Why, How, Explain, Evaluate, or Kya.",
            "invalid_questions": invalid_questions
        }), 400

    if is_guest:
        try:
            cid = int(candidate_id)
        except (TypeError, ValueError):
            return jsonify({"error": "Selected candidate was not found."}), 404
        if cid not in flask_session.get("guest_report_ids", []):
            return jsonify({"error": "Selected candidate was not found."}), 404
        candidate = ResumeResult.query.filter_by(id=cid, owner_id=None).first()
    else:
        candidate = ResumeResult.query.filter_by(id=candidate_id, owner_id=current_user.id).first()

    if not candidate:
        return jsonify({"error": "Selected candidate was not found."}), 404

    if is_guest:
        guest_jd_id = flask_session.get("guest_jd_id")
        latest_jd = JobDescription.query.filter_by(id=guest_jd_id, owner_id=None).first() if guest_jd_id else None
    else:
        latest_jd = JobDescription.query.filter_by(owner_id=current_user.id).order_by(JobDescription.created_at.desc()).first()

    job_context = latest_jd.job_description if latest_jd else ""
    job_context += (
        f"\n\nScreening Metrics:\nMatch Score: {candidate.match_score:.3f}%"
        f"\nATS Score: {candidate.ats_score:.3f}%"
        f"\nMatched Skills: {candidate.matched_skills or 'None'}"
        f"\nMissing Skills: {candidate.missing_skills or 'None'}"
    )
    answers = generate_interview_answers(
        candidate.resume_text,
        questions,
        job_context
    )

    if not answers or all(a.get("evidence") == "Please try again." for a in answers):
        return jsonify({"error": "AI is temporarily busy. Please try again in a few seconds."}), 502

    if is_guest:
        new_used = used_count + len(questions)
        flask_session["guest_questions_used"] = new_used
        remaining_after = max(0, GUEST_INTERVIEW_LIMIT - new_used)
        return jsonify({
            "candidate": candidate.candidate_name,
            "answers": answers,
            "history_id": None,
            "guest": True,
            "guest_remaining": remaining_after,
        })

    interview_session = InterviewSession(
        candidate_id=candidate.id,
        questions=json.dumps(questions),
        answers=json.dumps(answers),
        owner_id=current_user.id
    )
    db.session.add(interview_session)
    db.session.commit()

    return jsonify({
        "candidate": candidate.candidate_name,
        "answers": answers,
        "history_id": interview_session.id
    })


@app.route("/history")
@login_required
def history():
    history_records = ResumeResult.query.options(
        load_only(
            ResumeResult.id,
            ResumeResult.candidate_name,
            ResumeResult.filename,
            ResumeResult.match_score,
            ResumeResult.ats_score,
            ResumeResult.recommendation,
            ResumeResult.created_at,
        )
    ).filter_by(
        owner_id=current_user.id
    ).order_by(
        ResumeResult.created_at.desc()
    ).all()

    total_resumes = len(history_records)
    average_ats = 0
    highest_match = 0
    selected = 0

    if total_resumes > 0:
        average_ats = round(
            sum(item.ats_score for item in history_records) / total_resumes,
            3
        )
        highest_match = max(
            item.match_score for item in history_records
        )
        selected = len(
            [item for item in history_records if item.recommendation == "Selected"]
        )

    grouped = {}
    for item in history_records:
        display_name = (item.candidate_name or "Candidate").strip()
        key = display_name.lower()
        if key not in grouped:
            grouped[key] = {
                "key": key,
                "candidate_name": display_name,
                "records": [],
                "count": 0,
                "best_match": item.match_score,
                "best_ats": item.ats_score,
                "latest_at": item.created_at,
                "has_selected": False,
            }
        group = grouped[key]
        group["records"].append(item)
        group["count"] += 1
        if item.match_score > group["best_match"]:
            group["best_match"] = item.match_score
        if item.ats_score > group["best_ats"]:
            group["best_ats"] = item.ats_score
        if item.created_at > group["latest_at"]:
            group["latest_at"] = item.created_at
        if item.recommendation == "Selected":
            group["has_selected"] = True

    history_groups = list(grouped.values())

    return render_template(
        "history.html",
        history=history_records,
        history_groups=history_groups,
        total_resumes=total_resumes,
        average_ats=average_ats,
        highest_match=highest_match,
        selected=selected
    )


@app.route("/interview-history")
@login_required
def interview_history():
    sessions = InterviewSession.query.options(
        load_only(
            InterviewSession.id,
            InterviewSession.candidate_id,
            InterviewSession.questions,
            InterviewSession.created_at,
        ),
        joinedload(InterviewSession.candidate).load_only(ResumeResult.id, ResumeResult.candidate_name)
    ).filter_by(
        owner_id=current_user.id
    ).order_by(InterviewSession.created_at.desc()).all()

    grouped = {}
    for session in sessions:
        try:
            parsed_questions = json.loads(session.questions)
            session.question_list = [str(q).strip() for q in parsed_questions if str(q).strip()] if isinstance(parsed_questions, list) else []
        except Exception:
            session.question_list = []
        session.question_count = len(session.question_list)

        display_name = ((session.candidate.candidate_name if session.candidate else "") or "Candidate").strip()
        key = display_name.lower()
        if key not in grouped:
            grouped[key] = {
                "key": key,
                "candidate_name": display_name,
                "sessions": [],
                "session_count": 0,
                "total_questions": 0,
                "latest_at": session.created_at,
            }
        group = grouped[key]
        group["sessions"].append(session)
        group["session_count"] += 1
        group["total_questions"] += session.question_count
        if session.created_at > group["latest_at"]:
            group["latest_at"] = session.created_at

    candidate_groups = list(grouped.values())

    return render_template(
        "interview_history.html",
        sessions=sessions,
        candidate_groups=candidate_groups,
    )


@app.route("/interview-history/<int:id>")
@login_required
def interview_history_detail(id):
    session = InterviewSession.query.filter_by(id=id, owner_id=current_user.id).first_or_404()
    try:
        questions = json.loads(session.questions)
    except Exception:
        questions = []
    try:
        answers = json.loads(session.answers)
    except Exception:
        answers = []

    return render_template(
        "interview_history_detail.html",
        session=session,
        questions=questions,
        answers=answers
    )


@app.route("/interview-history/<int:id>/delete", methods=["POST"])
@login_required
def delete_interview_history(id):
    session = InterviewSession.query.filter_by(id=id, owner_id=current_user.id).first_or_404()
    db.session.delete(session)
    db.session.commit()
    flash("Saved interview deleted successfully.", "info")
    return redirect("/interview-history")


@app.route("/delete/<int:id>", methods=["POST"])
@login_required
def delete(id):
    record = ResumeResult.query.filter_by(id=id, owner_id=current_user.id).first_or_404()
    InterviewSession.query.filter_by(candidate_id=record.id, owner_id=current_user.id).delete()
    db.session.delete(record)
    db.session.commit()
    flash("Candidate resume deleted successfully.", "info")
    return redirect("/history")


@app.route("/view/<int:id>")
@login_required
def view(id):
    data = ResumeResult.query.filter_by(id=id, owner_id=current_user.id).first_or_404()

    return render_template(
        "view.html",
        data=data,
        summary_items=parse_resume_summary(data.resume_summary),
        matched_skills_list=parse_skills_list(data.matched_skills),
        missing_skills_list=parse_skills_list(data.missing_skills),
    )


@app.route("/report/<int:id>")
def download_report(id):
    if current_user.is_authenticated:
        candidate = ResumeResult.query.filter_by(id=id, owner_id=current_user.id).first_or_404()
    else:
        if id not in flask_session.get("guest_report_ids", []):
            flash("Please sign in or create a free account to download reports.", "info")
            return redirect(url_for("login", next=request.path))
        candidate = ResumeResult.query.filter_by(id=id, owner_id=None).first()
        if not candidate:
            flash("Please sign in or create a free account to download reports.", "info")
            return redirect(url_for("login", next=request.path))

    pdf = build_candidate_report(candidate)
    safe_name = "".join(char if char.isalnum() else "_" for char in candidate.candidate_name)
    return send_file(
        pdf,
        mimetype="application/pdf",
        as_attachment=True,
        download_name=f"smart_hire_report_{safe_name}.pdf"
    )


@app.route("/interview/<int:id>")
@login_required
def interview(id):
    ResumeResult.query.filter_by(id=id, owner_id=current_user.id).first_or_404()
    return redirect(f"/?candidate={id}#interview-assistant")


@app.route("/favicon.ico")
def favicon():
    return send_from_directory(
        os.path.join(app.root_path, "static", "images"),
        "logo.png",
        mimetype="image/png"
    )


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 7860 if os.getenv("SPACE_ID") else 5000))
    print("\n" + "=" * 55)
    print("  🚀 Smart-Hire AI Server is Running!")
    print(f"  👉 Open in your browser: http://127.0.0.1:{port}")
    print("=" * 55 + "\n")
    app.run(host="0.0.0.0", port=port, debug=False)

