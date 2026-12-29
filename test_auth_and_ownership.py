import json
import os
import unittest
from datetime import datetime
from werkzeug.security import generate_password_hash

# Force isolated in-memory database BEFORE importing main so real data is never wiped
os.environ["DATABASE_URL"] = "sqlite:///:memory:"

# Import app, db, models, and reset helpers from main
from main import app, db, User, ResumeResult, JobDescription, InterviewSession, generate_reset_token, verify_reset_token


class AuthAndOwnershipTestCase(unittest.TestCase):
    def setUp(self):
        # Configure app for testing
        app.config["TESTING"] = True
        app.config["WTF_CSRF_ENABLED"] = False
        self.app = app
        self.client = app.test_client()

        with app.app_context():
            assert str(db.engine.url) == "sqlite:///:memory:", (
                f"Refusing to run destructive tests against non-memory DB: {db.engine.url}"
            )
            db.create_all()

            # Create User 1: Alice
            self.alice = User(
                name="Alice Recruiter",
                email="alice@company.com",
                password_hash=generate_password_hash("password123")
            )
            # Create User 2: Bob
            self.bob = User(
                name="Bob Hiring",
                email="bob@company.com",
                password_hash=generate_password_hash("securepass456")
            )
            db.session.add_all([self.alice, self.bob])
            db.session.commit()

            # User 1 (Alice) records
            self.alice_jd = JobDescription(
                job_description="Senior Python & Flask Developer with SQL experience",
                owner_id=self.alice.id
            )
            self.alice_resume = ResumeResult(
                candidate_name="Alice Candidate",
                filename="alice_resume.pdf",
                match_score=88.5,
                ats_score=85.0,
                matched_skills="python, flask, sql",
                missing_skills="docker",
                resume_summary="Experienced Python engineer.",
                recommendation="Selected",
                resume_text="Senior Python Flask SQL engineer...",
                owner_id=self.alice.id
            )
            db.session.add_all([self.alice_jd, self.alice_resume])
            db.session.commit()

            self.alice_session = InterviewSession(
                candidate_id=self.alice_resume.id,
                questions=json.dumps(["What is candidate's Python background?"]),
                answers=json.dumps([{"question": "What is candidate's Python background?", "answer": "5 years Flask and SQL", "evidence": "Resume", "status": "matched"}]),
                owner_id=self.alice.id
            )
            db.session.add(self.alice_session)

            # User 2 (Bob) records
            self.bob_jd = JobDescription(
                job_description="React and Node.js Full Stack Engineer",
                owner_id=self.bob.id
            )
            self.bob_resume = ResumeResult(
                candidate_name="Bob Candidate",
                filename="bob_resume.pdf",
                match_score=72.0,
                ats_score=70.0,
                matched_skills="react, javascript",
                missing_skills="node.js",
                resume_summary="Frontend developer with React experience.",
                recommendation="Rejected",
                resume_text="React JavaScript frontend engineer...",
                owner_id=self.bob.id
            )
            db.session.add_all([self.bob_jd, self.bob_resume])
            db.session.commit()

            self.bob_session = InterviewSession(
                candidate_id=self.bob_resume.id,
                questions=json.dumps(["Does candidate know Node.js?"]),
                answers=json.dumps([{"question": "Does candidate know Node.js?", "answer": "Not mentioned in resume", "evidence": "None", "status": "missing"}]),
                owner_id=self.bob.id
            )
            db.session.add(self.bob_session)

            # Unowned legacy records (owner_id is NULL)
            self.legacy_resume = ResumeResult(
                candidate_name="Legacy Unowned Candidate",
                filename="legacy_resume.pdf",
                match_score=90.0,
                ats_score=90.0,
                matched_skills="python",
                missing_skills="",
                resume_summary="Old unowned resume record",
                recommendation="Selected",
                resume_text="Unowned resume from legacy system",
                owner_id=None
            )
            self.legacy_jd = JobDescription(
                job_description="Unowned legacy JD",
                owner_id=None
            )
            db.session.add_all([self.legacy_resume, self.legacy_jd])
            db.session.commit()

            self.legacy_session = InterviewSession(
                candidate_id=self.legacy_resume.id,
                questions=json.dumps(["Legacy question?"]),
                answers=json.dumps([{"question": "Legacy question?", "answer": "Old answer", "evidence": "Legacy", "status": "matched"}]),
                owner_id=None
            )
            db.session.add(self.legacy_session)
            db.session.commit()

            # Store IDs for assertion checks
            self.alice_id = self.alice.id
            self.bob_id = self.bob.id
            self.alice_resume_id = self.alice_resume.id
            self.bob_resume_id = self.bob_resume.id
            self.legacy_resume_id = self.legacy_resume.id
            self.alice_session_id = self.alice_session.id
            self.bob_session_id = self.bob_session.id
            self.legacy_session_id = self.legacy_session.id

    def tearDown(self):
        with self.app.app_context():
            from main import _user_cache
            _user_cache.clear()
            db.session.remove()
            db.drop_all()

    def login(self, email, password):
        return self.client.post("/login", data={
            "email": email,
            "password": password
        }, follow_redirects=True)

    def logout(self):
        return self.client.post("/logout", follow_redirects=True)

    # -------------------------------------------------------------
    # 1. AUTHENTICATION PROTECTION (Unauthenticated Access)
    # -------------------------------------------------------------
    def test_unauthenticated_redirects(self):
        """Protected routes must redirect unauthenticated requests to /login; initial / is public."""
        # First visit to main dashboard is allowed for guests
        self.assertEqual(self.client.get("/").status_code, 200)

        protected_urls = [
            "/history",
            f"/view/{self.alice_resume_id}",
            f"/report/{self.alice_resume_id}",
            f"/interview/{self.alice_resume_id}",
            "/interview-history",
            f"/interview-history/{self.alice_session_id}",
        ]
        for url in protected_urls:
            response = self.client.get(url)
            self.assertEqual(response.status_code, 302, f"URL {url} should redirect unauthenticated requests")
            self.assertIn("/login", response.headers["Location"])

    def test_login_invalid_credentials(self):
        """Invalid credentials should show error message."""
        response = self.login("alice@company.com", "wrongpassword")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Invalid email or password", response.data)

    def test_registration_flow(self):
        """New user can register, gets auto-authenticated, and accesses dashboard."""
        response = self.client.post("/register", data={
            "name": "Charlie Recruiter",
            "email": "charlie@company.com",
            "password": "password789",
            "confirm_password": "password789"
        }, follow_redirects=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Charlie Recruiter", response.data)

        # Verify Charlie cannot see Alice or Bob or Legacy resumes
        history_resp = self.client.get("/history")
        self.assertNotIn(b"Alice Candidate", history_resp.data)
        self.assertNotIn(b"Bob Candidate", history_resp.data)
        self.assertNotIn(b"Legacy Unowned Candidate", history_resp.data)

    def test_registration_validation(self):
        """Duplicate email or password mismatch must fail registration."""
        # Duplicate email
        resp = self.client.post("/register", data={
            "name": "Duplicate Alice",
            "email": "alice@company.com",
            "password": "password123",
            "confirm_password": "password123"
        }, follow_redirects=True)
        self.assertIn(b"already exists", resp.data)

        # Mismatched password
        resp2 = self.client.post("/register", data={
            "name": "David",
            "email": "david@company.com",
            "password": "password123",
            "confirm_password": "mismatchpass"
        }, follow_redirects=True)
        self.assertIn(b"Passwords do not match", resp2.data)

    # -------------------------------------------------------------
    # 2. DATA OWNERSHIP & ISOLATION
    # -------------------------------------------------------------
    def test_history_data_isolation(self):
        """Each user only sees their own resumes and statistics in /history."""
        # Login as Alice
        self.login("alice@company.com", "password123")
        resp = self.client.get("/history")
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Alice Candidate", resp.data)
        self.assertNotIn(b"Bob Candidate", resp.data)
        self.assertNotIn(b"Legacy Unowned Candidate", resp.data)
        self.logout()

        # Login as Bob
        self.login("bob@company.com", "securepass456")
        resp = self.client.get("/history")
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Bob Candidate", resp.data)
        self.assertNotIn(b"Alice Candidate", resp.data)
        self.assertNotIn(b"Legacy Unowned Candidate", resp.data)

    def test_dashboard_candidate_dropdown_isolation(self):
        """Dashboard dropdown only lists candidates owned by current user."""
        self.login("alice@company.com", "password123")
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Alice Candidate", resp.data)
        self.assertNotIn(b"Bob Candidate", resp.data)
        self.assertNotIn(b"Legacy Unowned Candidate", resp.data)
        self.logout()

    def test_view_detail_isolation(self):
        """Users can only view their own candidate resume details; others get 404."""
        self.login("alice@company.com", "password123")
        # Alice viewing her own resume -> 200 OK
        resp = self.client.get(f"/view/{self.alice_resume_id}")
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Alice Candidate", resp.data)

        # Alice trying to view Bob's resume -> 404
        resp = self.client.get(f"/view/{self.bob_resume_id}")
        self.assertEqual(resp.status_code, 404)

        # Alice trying to view Legacy unowned resume -> 404
        resp = self.client.get(f"/view/{self.legacy_resume_id}")
        self.assertEqual(resp.status_code, 404)
        self.logout()

    def test_download_report_isolation(self):
        """Users can only download PDF reports for their own candidates."""
        self.login("bob@company.com", "securepass456")
        # Bob downloading Alice's candidate report -> 404
        resp = self.client.get(f"/report/{self.alice_resume_id}")
        self.assertEqual(resp.status_code, 404)

        # Bob downloading Legacy unowned report -> 404
        resp = self.client.get(f"/report/{self.legacy_resume_id}")
        self.assertEqual(resp.status_code, 404)

        # Bob downloading his own report -> 200 and PDF mime type
        resp = self.client.get(f"/report/{self.bob_resume_id}")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.mimetype, "application/pdf")
        self.assertTrue(len(resp.data) > 0)
        self.logout()

    def test_delete_candidate_isolation(self):
        """Users cannot delete other users' or unowned resumes, and GET is disallowed."""
        self.login("bob@company.com", "securepass456")
        # GET requests must be rejected (405 Method Not Allowed)
        self.assertEqual(self.client.get(f"/delete/{self.bob_resume_id}").status_code, 405)
        self.assertEqual(self.client.get("/logout").status_code, 405)

        # Bob tries to delete Alice's resume -> 404
        resp = self.client.post(f"/delete/{self.alice_resume_id}")
        self.assertEqual(resp.status_code, 404)

        # Bob tries to delete Legacy unowned resume -> 404
        resp = self.client.post(f"/delete/{self.legacy_resume_id}")
        self.assertEqual(resp.status_code, 404)

        # Verify Alice's resume still exists in database
        with self.app.app_context():
            cand = db.session.get(ResumeResult, self.alice_resume_id)
            self.assertIsNotNone(cand)

        # Bob deletes his own resume -> 302 / success
        resp = self.client.post(f"/delete/{self.bob_resume_id}", follow_redirects=True)
        self.assertEqual(resp.status_code, 200)
        with self.app.app_context():
            cand = db.session.get(ResumeResult, self.bob_resume_id)
            self.assertIsNone(cand)
        self.logout()

    def test_interview_history_isolation(self):
        """Users can only access their own saved interview history sessions."""
        self.login("alice@company.com", "password123")
        # Alice viewing interview history list
        resp = self.client.get("/interview-history")
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Alice Candidate", resp.data)
        self.assertNotIn(b"Bob Candidate", resp.data)
        self.assertNotIn(b"Legacy Unowned Candidate", resp.data)

        # Alice viewing detail of her session -> 200
        resp = self.client.get(f"/interview-history/{self.alice_session_id}")
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"What is candidate", resp.data)

        # Alice viewing Bob's session -> 404
        resp = self.client.get(f"/interview-history/{self.bob_session_id}")
        self.assertEqual(resp.status_code, 404)

        # Alice viewing Legacy unowned session -> 404
        resp = self.client.get(f"/interview-history/{self.legacy_session_id}")
        self.assertEqual(resp.status_code, 404)

        # Alice tries to delete Bob's session -> 404
        resp = self.client.post(f"/interview-history/{self.bob_session_id}/delete")
        self.assertEqual(resp.status_code, 404)

        # Alice deletes her own session -> 302
        resp = self.client.post(f"/interview-history/{self.alice_session_id}/delete", follow_redirects=True)
        self.assertEqual(resp.status_code, 200)
        with self.app.app_context():
            sess = db.session.get(InterviewSession, self.alice_session_id)
            self.assertIsNone(sess)
        self.logout()

    def test_interview_api_cross_tenant_rejection(self):
        """POST /api/interview-answer rejects candidate IDs owned by other users or unowned."""
        self.login("bob@company.com", "securepass456")

        # Bob attempts to trigger AI interview on Alice's candidate
        resp = self.client.post("/api/interview-answer", json={
            "candidate_id": self.alice_resume_id,
            "questions": ["What is Python experience?"]
        })
        self.assertEqual(resp.status_code, 404)
        data = resp.get_json()
        self.assertIn("not found", data["error"].lower())

        # Bob attempts to trigger AI interview on unowned candidate
        resp2 = self.client.post("/api/interview-answer", json={
            "candidate_id": self.legacy_resume_id,
            "questions": ["What is Python experience?"]
        })
        self.assertEqual(resp2.status_code, 404)
        self.logout()

    def test_forgot_password_flow(self):
        """Test forgot password request and token generation."""
        # 1. GET forgot-password page
        resp = self.client.get("/forgot-password")
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Forgot Password", resp.data)

        # 2. POST with non-existent email
        resp = self.client.post("/forgot-password", data={"email": "nobody@nowhere.com"}, follow_redirects=True)
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"No account found with this email", resp.data)

        # 3. POST with valid existing user email
        resp = self.client.post("/forgot-password", data={"email": "alice@company.com"}, follow_redirects=True)
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Password reset link has been generated", resp.data)
        self.assertIn(b"/reset-password/", resp.data)

    def test_reset_password_invalid_token(self):
        """Test reset password with invalid or tampered token."""
        resp = self.client.get("/reset-password/invalid-token-12345", follow_redirects=True)
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"invalid or has expired", resp.data)

    def test_reset_password_success_and_login(self):
        """Test resetting password successfully and logging in with the new password."""
        token = generate_reset_token("alice@company.com")
        self.assertIsNotNone(token)
        self.assertEqual(verify_reset_token(token), "alice@company.com")

        # GET reset password page with valid token
        resp = self.client.get(f"/reset-password/{token}")
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Set New Password", resp.data)
        self.assertIn(b"alice@company.com", resp.data)

        # POST with password mismatch
        resp = self.client.post(f"/reset-password/{token}", data={
            "password": "brandnewpassword1",
            "confirm_password": "differentpassword"
        })
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Passwords do not match", resp.data)

        # POST with short password
        resp = self.client.post(f"/reset-password/{token}", data={
            "password": "123",
            "confirm_password": "123"
        })
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Password must be at least 6 characters", resp.data)

        # POST with valid matching password -> auto-logs in
        resp = self.client.post(f"/reset-password/{token}", data={
            "password": "brandnewpassword1",
            "confirm_password": "brandnewpassword1"
        }, follow_redirects=True)
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"successfully reset", resp.data)

        # Alice logs out and logs in again with her new password -> SUCCESS
        self.logout()
        login_resp = self.login("alice@company.com", "brandnewpassword1")
        self.assertEqual(login_resp.status_code, 200)
        self.assertIn(b"Welcome back, Alice Recruiter!", login_resp.data)

        # Old password no longer works
        self.logout()
        fail_resp = self.login("alice@company.com", "password123")
        self.assertIn(b"Invalid email or password", fail_resp.data)

    def test_skill_word_boundaries(self):
        """Ensure extract_jd_skills matches whole skills without false substring hits."""
        from main import extract_jd_skills
        self.assertNotIn("c", extract_jd_skills("Experience with cloud security and scikit-learn"))
        self.assertNotIn("java", extract_jd_skills("Senior JavaScript and React engineer"))
        self.assertNotIn("git", extract_jd_skills("Experience publishing packages on GitHub and digital media"))
        self.assertNotIn("aws", extract_jd_skills("Knowledge of corporate laws"))
        self.assertEqual(
            sorted(extract_jd_skills("Strong C, C++, Java, Node.js, Scikit-learn, Git, and AWS experience.")),
            ["aws", "c", "c++", "git", "java", "node.js", "scikit-learn"],
        )

    def test_guest_access_interview_limit_and_modal_claim(self):
        """Guests can screen unlimited resumes, use interview once (<=10 Qs), and claim data via AJAX register."""
        from io import BytesIO
        from unittest.mock import patch
        from reportlab.pdfgen import canvas

        def make_pdf(text):
            buf = BytesIO()
            c = canvas.Canvas(buf)
            c.drawString(72, 720, text)
            c.save()
            buf.seek(0)
            return buf

        # 0. Login page shows Continue as Guest button
        login_page = self.client.get("/login")
        self.assertEqual(login_page.status_code, 200)
        self.assertIn(b"Continue as Guest", login_page.data)

        # 1. Guest can upload 3 PDFs at once (no 2-PDF limit)
        with patch("main.compute_similarity_scores", return_value=[82.5, 65.0, 41.2]), \
             patch("main.generate_resume_summary", return_value="Role: Python Dev\nExperience: 3 yrs\nTop Skills: Python\nRecommendation: Fit"):
            resp_ok = self.client.post("/", data={
                "job_description": "Python Flask developer",
                "resume": [
                    (make_pdf("Python Flask resume 1"), "guest1.pdf"),
                    (make_pdf("Python Flask resume 2"), "guest2.pdf"),
                    (make_pdf("Graphic designer resume"), "guest3.pdf"),
                ],
            }, content_type="multipart/form-data")

        self.assertEqual(resp_ok.status_code, 200)
        self.assertIn(b"guest1.pdf", resp_ok.data)
        self.assertIn(b"guest3.pdf", resp_ok.data)
        self.assertIn(b'id="authModal"', resp_ok.data)

        with self.client.session_transaction() as sess:
            guest_ids = sess.get("guest_report_ids", [])
            self.assertEqual(len(guest_ids), 3)

        # 2. Guest can revisit / and download their own PDFs, but not other users' reports
        self.assertEqual(self.client.get("/").status_code, 200)
        dl1 = self.client.get(f"/report/{guest_ids[0]}")
        self.assertEqual(dl1.status_code, 200)
        self.assertEqual(dl1.mimetype, "application/pdf")
        self.assertEqual(self.client.get(f"/report/{self.alice_resume_id}").status_code, 302)
        self.assertEqual(self.client.get(f"/report/{self.legacy_resume_id}").status_code, 302)

        # 3. Guest interview: >10 questions rejected without consuming free trial
        eleven_qs = [f"What about skill {i}?" for i in range(1, 12)]
        resp_11 = self.client.post("/api/interview-answer", json={
            "candidate_id": guest_ids[0],
            "questions": eleven_qs,
        })
        self.assertEqual(resp_11.status_code, 400)
        self.assertIn("10", resp_11.get_json()["error"])

        # Guest cannot query another user's candidate
        resp_other = self.client.post("/api/interview-answer", json={
            "candidate_id": self.alice_resume_id,
            "questions": ["What is Python experience?"],
        })
        self.assertEqual(resp_other.status_code, 404)

        # 3 questions succeed first -> 7 remaining
        three_qs = [f"What about skill {i}?" for i in range(1, 4)]
        fake_3 = [{"question": q, "answer": "Shown in resume.", "evidence": "Resume", "status": "matched"} for q in three_qs]
        with patch("main.generate_interview_answers", return_value=fake_3):
            resp_3 = self.client.post("/api/interview-answer", json={
                "candidate_id": guest_ids[0],
                "questions": three_qs,
            })
        self.assertEqual(resp_3.status_code, 200)
        data_3 = resp_3.get_json()
        self.assertTrue(data_3["guest"])
        self.assertIsNone(data_3["history_id"])
        self.assertEqual(data_3["guest_remaining"], 7)

        # Asking 8 when only 7 remain -> 400 (does NOT burn remaining 7)
        eight_qs = [f"What about extra {i}?" for i in range(1, 9)]
        resp_8 = self.client.post("/api/interview-answer", json={
            "candidate_id": guest_ids[0],
            "questions": eight_qs,
        })
        self.assertEqual(resp_8.status_code, 400)
        self.assertEqual(resp_8.get_json()["guest_remaining"], 7)

        # Asking remaining 7 succeeds -> 0 remaining
        seven_qs = [f"What about final {i}?" for i in range(1, 8)]
        fake_7 = [{"question": q, "answer": "Shown in resume.", "evidence": "Resume", "status": "matched"} for q in seven_qs]
        with patch("main.generate_interview_answers", return_value=fake_7):
            resp_7 = self.client.post("/api/interview-answer", json={
                "candidate_id": guest_ids[0],
                "questions": seven_qs,
            })
        self.assertEqual(resp_7.status_code, 200)
        self.assertEqual(resp_7.get_json()["guest_remaining"], 0)

        # Asking 1 more when 0 remain -> 401 auth_required to trigger modal
        resp_over = self.client.post("/api/interview-answer", json={
            "candidate_id": guest_ids[0],
            "questions": ["Does candidate know SQL?"],
        })
        self.assertEqual(resp_over.status_code, 401)
        self.assertTrue(resp_over.get_json().get("auth_required"))

        # 4. AJAX registration claims the guest's screened resumes seamlessly
        reg_resp = self.client.post("/register", data={
            "name": "Guest Upgraded",
            "email": "guest.upgraded@example.com",
            "password": "password123",
            "confirm_password": "password123",
        }, headers={"X-Requested-With": "fetch"})
        self.assertEqual(reg_resp.status_code, 200)
        reg_json = reg_resp.get_json()
        self.assertTrue(reg_json["ok"])
        self.assertIn("csrf_token", reg_json)
        self.assertEqual(reg_json["user"]["name"], "Guest Upgraded")

        # Now /history shows all 3 claimed resumes!
        hist = self.client.get("/history")
        self.assertEqual(hist.status_code, 200)
        self.assertIn(b"guest1", hist.data)
        self.assertIn(b"guest3", hist.data)


if __name__ == "__main__":
    unittest.main()

