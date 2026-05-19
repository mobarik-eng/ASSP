-- ═══════════════════════════════════════════════════════════════════
--  ASSP v2 — Database Tables
--
--  HOW TO IMPORT (important!):
--  1. Open phpMyAdmin → click "assp_db" on the LEFT panel
--  2. Click the "Import" tab at the TOP
--  3. Choose this file → click Go
--
--  DO NOT run from the Server-level SQL tab!
-- ═══════════════════════════════════════════════════════════════════

SET FOREIGN_KEY_CHECKS = 0;

-- Drop tables if they already exist (safe re-import)
DROP TABLE IF EXISTS reset_tokens;
DROP TABLE IF EXISTS checklist;
DROP TABLE IF EXISTS subjects;
DROP TABLE IF EXISTS users;

SET FOREIGN_KEY_CHECKS = 1;

-- ─────────────────────────────────────────────────────────────────
--  1. USERS
--  daily_hours = total study hours per day (shared across subjects)
-- ─────────────────────────────────────────────────────────────────
CREATE TABLE users (
  id          INT UNSIGNED  NOT NULL AUTO_INCREMENT,
  username    VARCHAR(80)   NOT NULL,
  email       VARCHAR(120)  NOT NULL,
  password    VARCHAR(256)  NOT NULL,
  avatar      VARCHAR(255)  DEFAULT NULL,
  lang        VARCHAR(4)    NOT NULL DEFAULT 'en',
  daily_hours DECIMAL(4,1)  NOT NULL DEFAULT 4.0,
  created_at  DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uq_username (username),
  UNIQUE KEY uq_email    (email)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ─────────────────────────────────────────────────────────────────
--  2. SUBJECTS
--  No daily_hours here — it is on the users table now
-- ─────────────────────────────────────────────────────────────────
CREATE TABLE subjects (
  id             INT UNSIGNED  NOT NULL AUTO_INCREMENT,
  user_id        INT UNSIGNED  NOT NULL,
  name           VARCHAR(120)  NOT NULL,
  type           ENUM('exam','course','selftaught','research') NOT NULL DEFAULT 'exam',
  priority       TINYINT       NOT NULL DEFAULT 3,
  difficulty     ENUM('easy','medium','hard')                  NOT NULL DEFAULT 'medium',
  start_date     DATE          NOT NULL,
  end_date       DATE          NOT NULL,
  material_type  ENUM('none','chapters','slides','pages','pdf')         DEFAULT 'none',
  material_count INT                                                     DEFAULT NULL,
  ai_plan        LONGTEXT                                                DEFAULT NULL,
  created_at     DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  CONSTRAINT fk_subj_user
    FOREIGN KEY (user_id) REFERENCES users(id)
    ON DELETE CASCADE ON UPDATE CASCADE,
  INDEX idx_subj_user  (user_id),
  INDEX idx_subj_dates (start_date, end_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ─────────────────────────────────────────────────────────────────
--  3. CHECKLIST
--  status: pending | done | forgotten | recovered
-- ─────────────────────────────────────────────────────────────────
CREATE TABLE checklist (
  id         INT UNSIGNED  NOT NULL AUTO_INCREMENT,
  subject_id INT UNSIGNED  NOT NULL,
  task_date  DATE          NOT NULL,
  task_text  TEXT          NOT NULL,
  status     ENUM('pending','done','forgotten','recovered') NOT NULL DEFAULT 'pending',
  PRIMARY KEY (id),
  CONSTRAINT fk_check_subj
    FOREIGN KEY (subject_id) REFERENCES subjects(id)
    ON DELETE CASCADE ON UPDATE CASCADE,
  INDEX idx_check_subj_date (subject_id, task_date),
  INDEX idx_check_status    (status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ─────────────────────────────────────────────────────────────────
--  4. RESET TOKENS
-- ─────────────────────────────────────────────────────────────────
CREATE TABLE reset_tokens (
  id      INT UNSIGNED  NOT NULL AUTO_INCREMENT,
  email   VARCHAR(120)  NOT NULL,
  token   VARCHAR(128)  NOT NULL,
  expires DATETIME      NOT NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uq_token (token),
  INDEX  idx_rt_email (email)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ═══════════════════════════════════════════════════════════════════
--  VIEWS
-- ═══════════════════════════════════════════════════════════════════

DROP VIEW IF EXISTS v_subject_progress;
CREATE VIEW v_subject_progress AS
SELECT
  s.id                                                              AS subject_id,
  s.user_id,
  s.name,
  s.type,
  s.priority,
  s.difficulty,
  s.start_date,
  s.end_date,
  s.material_type,
  s.material_count,
  COUNT(c.id)                                                       AS total_tasks,
  COALESCE(SUM(c.status IN ('done','recovered')), 0)               AS done_tasks,
  COALESCE(SUM(c.status = 'forgotten'), 0)                         AS forgotten_tasks,
  ROUND(
    COALESCE(SUM(c.status IN ('done','recovered')), 0)
    / NULLIF(COUNT(c.id), 0) * 100, 1
  )                                                                 AS progress_pct,
  DATEDIFF(s.end_date, CURDATE())                                   AS days_remaining,
  CASE
    WHEN CURDATE() BETWEEN s.start_date AND s.end_date THEN 1
    ELSE 0
  END                                                               AS is_active_today
FROM subjects s
LEFT JOIN checklist c ON c.subject_id = s.id
GROUP BY s.id;

DROP VIEW IF EXISTS v_daily_summary;
CREATE VIEW v_daily_summary AS
SELECT
  c.subject_id,
  c.task_date,
  COUNT(c.id)                                        AS total,
  COALESCE(SUM(c.status IN ('done','recovered')), 0) AS done,
  ROUND(
    COALESCE(SUM(c.status IN ('done','recovered')), 0)
    / NULLIF(COUNT(c.id), 0) * 100, 1
  )                                                  AS pct
FROM checklist c
GROUP BY c.subject_id, c.task_date;

-- ═══════════════════════════════════════════════════════════════════
--  SAMPLE DATA  (password = "password123")
-- ═══════════════════════════════════════════════════════════════════

INSERT INTO users (username, email, password, lang, daily_hours) VALUES
  ('demo', 'demo@assp.io',
   'ef92b778bafe771e89245b89ecbc08a44a4e166c06659911881f383d4473e94f',
   'en', 6.0);

INSERT INTO subjects (user_id, name, type, priority, difficulty, start_date, end_date, material_type, material_count) VALUES
  (1, 'Mathematics',        'exam',       1, 'hard',   CURDATE(), DATE_ADD(CURDATE(), INTERVAL 30 DAY), 'chapters', 12),
  (1, 'Python Programming', 'selftaught', 2, 'medium', CURDATE(), DATE_ADD(CURDATE(), INTERVAL 60 DAY), 'none',     NULL),
  (1, 'History',            'course',     4, 'easy',   CURDATE(), DATE_ADD(CURDATE(), INTERVAL 45 DAY), 'pages',    200);

INSERT INTO checklist (subject_id, task_date, task_text, status) VALUES
  (1, CURDATE(), 'Read Chapter 1: Algebra fundamentals (pp. 1-24)', 'done'),
  (1, CURDATE(), 'Solve exercise set 1A — 10 problems',             'pending'),
  (1, CURDATE(), 'Watch Khan Academy: Linear equations (30 min)',   'pending'),
  (2, CURDATE(), 'Install Python 3.12 and set up VS Code',          'done'),
  (2, CURDATE(), 'Complete Hello World and variables chapter',       'pending'),
  (3, CURDATE(), 'Read pages 1-20: Introduction',                   'pending'),
  (1, DATE_SUB(CURDATE(), INTERVAL 1 DAY), 'Pre-test self-assessment', 'pending'),
  (2, DATE_SUB(CURDATE(), INTERVAL 1 DAY), 'Research Python resources', 'done');

SELECT 'ASSP v2 tables created OK' AS status;
