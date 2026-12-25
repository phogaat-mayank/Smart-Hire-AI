-- =============================================================================
-- Proposed Database Migration SQL (REVIEW ONLY - NOT AUTO-EXECUTED)
-- Backup your database BEFORE running any migration statements!
--
-- PostgreSQL backup example:
--   pg_dump "$DATABASE_URL" > backup_smart_hire.sql
--
-- SQLite backup example:
--   copy instance\results.db instance\results.db.bak
-- =============================================================================

-- 1. Safe performance indexes (non-destructive, safe on existing data)
CREATE INDEX IF NOT EXISTS ix_resume_result_owner_created
    ON resume_result (owner_id, created_at DESC);

CREATE INDEX IF NOT EXISTS ix_job_description_owner_created
    ON job_description (owner_id, created_at DESC);

CREATE INDEX IF NOT EXISTS ix_interview_session_owner_created
    ON interview_session (owner_id, created_at DESC);

CREATE INDEX IF NOT EXISTS ix_interview_session_candidate_id
    ON interview_session (candidate_id);

-- 2. OPTIONAL (PostgreSQL only): Case-insensitive unique email index
-- Verify zero duplicates first:
--   SELECT lower(email), count(*) FROM "user" GROUP BY lower(email) HAVING count(*) > 1;
-- CREATE UNIQUE INDEX IF NOT EXISTS ix_user_email_lower ON "user" (lower(email));

-- 3. OPTIONAL (Manual approval required - DESTRUCTIVE):
-- Legacy column `ai_interview` is no longer written by the application.
-- Verify no rows contain needed data first:
--   SELECT count(*) FROM resume_result WHERE ai_interview IS NOT NULL AND ai_interview <> '';
-- ALTER TABLE resume_result DROP COLUMN ai_interview;

-- 4. OPTIONAL (Manual approval required - CHECK NULLS FIRST):
-- Legacy rows may have NULL owner_id. Only enforce NOT NULL after verifying 0 NULL rows:
--   SELECT count(*) FROM resume_result WHERE owner_id IS NULL;
--   SELECT count(*) FROM job_description WHERE owner_id IS NULL;
--   SELECT count(*) FROM interview_session WHERE owner_id IS NULL;
-- ALTER TABLE resume_result ALTER COLUMN owner_id SET NOT NULL;
-- ALTER TABLE job_description ALTER COLUMN owner_id SET NOT NULL;
-- ALTER TABLE interview_session ALTER COLUMN owner_id SET NOT NULL;
