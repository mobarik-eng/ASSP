from flask import Flask, render_template, render_template_string, request, redirect, url_for, session, jsonify
import mysql.connector, requests, json, hashlib, secrets, os
from datetime import datetime, timedelta, date
from functools import wraps
from werkzeug.utils import secure_filename

import os as _os
_BASE = _os.path.dirname(_os.path.abspath(__file__))
app = Flask(
    __name__,
    template_folder=_os.path.join(_BASE, 'templates'),
    static_folder=_os.path.join(_BASE, 'static')
)
app.secret_key = "assp_v2_secret_2025"

# ── CONFIG ─────────────────────────────────────────────────────────────────────
DB            = dict(host="localhost", user="root", password="", database="assp_db")
OR_KEY = os.environ.get("OPENROUTER_API_KEY", "")
OR_URL        = "https://openrouter.ai/api/v1/chat/completions"
OR_MODEL      = "google/gemini-2.0-flash-exp:free"
UPLOAD_FOLDER = os.path.join("static", "avatars")
ALLOWED_EXT   = {"png", "jpg", "jpeg", "gif", "webp"}
app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

def get_db():
    return mysql.connector.connect(**DB)

def hash_pw(pw):
    return hashlib.sha256(pw.encode()).hexdigest()

def allowed_file(f):
    return "." in f and f.rsplit(".", 1)[1].lower() in ALLOWED_EXT

def login_required(f):
    @wraps(f)
    def dec(*a, **kw):
        if "user_id" not in session:
            return redirect(url_for("login"))
        return f(*a, **kw)
    return dec

# ── AI ─────────────────────────────────────────────────────────────────────────
def ask_ai(prompt, lang="en"):
    lang_note = "Respond in Somali." if lang == "so" else "Respond in English."
    headers = {"Authorization": f"Bearer {OR_KEY}", "Content-Type": "application/json"}
    body = {
        "model": OR_MODEL,
        "messages": [
            {"role": "system", "content": f"You are ASSP, a smart study assistant. {lang_note}"},
            {"role": "user",   "content": prompt}
        ]
    }
    try:
        r = requests.post(OR_URL, headers=headers, json=body, timeout=40)
        return r.json()["choices"][0]["message"]["content"]
    except Exception as e:
        return f"AI error: {e}"

def clean_json(raw):
    s = raw.strip()
    if "```" in s:
        parts = s.split("```")
        s = parts[1] if len(parts) > 1 else s
        if s.startswith("json"):
            s = s[4:]
    return s.strip()

FALLBACK_QUOTES_EN = [
    "Every step forward counts. Keep going!",
    "Small daily progress leads to big results.",
    "Your future self will thank you for studying today.",
    "Consistency beats perfection. Stay focused!",
]
FALLBACK_QUOTES_SO = [
    "Tallaalba tallaabo ayuu leeyahay. Sii wad!",
    "Horumar yar maalin kasta wuxuu keenaa natiijooyin weyn.",
    "Adiga mustaqbalkaagu waad ku mahadsanaan doontaa maanta.",
]

def progress_quote(lang, overall_pct, today_done, today_total, name):
    """Quote based on TODAY's progress, not just overall."""
    if today_total == 0:
        today_ctx = f"has no tasks scheduled today (overall {overall_pct}% done)"
        mood      = "taking a study break today"
    elif today_done == 0:
        today_ctx = f"has {today_total} tasks today and hasn\'t started yet"
        mood      = "about to start studying"
    elif today_done >= today_total:
        today_ctx = f"just completed ALL {today_total} tasks for today"
        mood      = "finished everything for today"
    else:
        pct_today = round(today_done / today_total * 100)
        today_ctx = f"completed {today_done} of {today_total} tasks today ({pct_today}%)"
        mood      = "making great progress" if pct_today >= 50 else "getting warmed up"

    prompt = (
        f"Write ONE short motivational quote for a student named {name} "
        f"who {today_ctx}. Mood: {mood}. "
        "Just the quote, no author, no extra text, max 20 words."
    )
    result = ask_ai(prompt, lang)
    if not result or result.startswith("AI error"):
        import random
        return random.choice(FALLBACK_QUOTES_SO if lang == "so" else FALLBACK_QUOTES_EN)
    return result

# ══════════════════════════════════════════════════════════════════════════════
#  SMART DAILY HOURS ALLOCATION
#  Total daily hours (user sets once) → split among active subjects by:
#  Priority × Difficulty × Urgency
# ══════════════════════════════════════════════════════════════════════════════
def allocate_daily_hours(subjects, total_hours):
    today = date.today()
    diff_map = {"hard": 3, "medium": 2, "easy": 1}

    def to_date(v):
        if isinstance(v, date): return v
        return datetime.strptime(str(v), "%Y-%m-%d").date()

    active = [s for s in subjects
              if to_date(s["start_date"]) <= today <= to_date(s["end_date"])]

    def weight(s):
        p  = 6 - int(s["priority"])          # 1→5pts … 5→1pt
        d  = diff_map.get(s["difficulty"], 2)
        dr = int(s["days_remaining"] or 999)
        u  = 3 if dr <= 3 else (2 if dr <= 7 else 1)
        return max(p * d * u, 1)

    if not active:
        for s in subjects:
            s["allocated_hours"] = 0
            s["weight_pct"]      = 0
        return subjects

    weights   = {s["id"]: weight(s) for s in active}
    total_w   = sum(weights.values()) or 1
    active_ids = {s["id"] for s in active}

    for s in subjects:
        if s["id"] in active_ids:
            share = weights[s["id"]] / total_w
            s["allocated_hours"] = round(total_hours * share, 1)
            s["weight_pct"]      = round(share * 100)
        else:
            s["allocated_hours"] = 0
            s["weight_pct"]      = 0
    return subjects

# ── DB INIT ────────────────────────────────────────────────────────────────────
def init_db():
    db = get_db(); c = db.cursor()
    # users — with avatar
    c.execute("""CREATE TABLE IF NOT EXISTS users(
        id         INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
        username   VARCHAR(80)  UNIQUE NOT NULL,
        email      VARCHAR(120) UNIQUE NOT NULL,
        password   VARCHAR(256) NOT NULL,
        avatar     VARCHAR(255) DEFAULT NULL,
        lang       VARCHAR(4)   DEFAULT 'en',
        daily_hours DECIMAL(4,1) DEFAULT 4.0,
        created_at DATETIME     DEFAULT CURRENT_TIMESTAMP
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""")

    # subjects — NO daily_hours column (moved to users)
    c.execute("""CREATE TABLE IF NOT EXISTS subjects(
        id             INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
        user_id        INT UNSIGNED NOT NULL,
        name           VARCHAR(120) NOT NULL,
        type           ENUM('exam','course','selftaught','research') DEFAULT 'exam',
        priority       TINYINT DEFAULT 3,
        difficulty     ENUM('easy','medium','hard') DEFAULT 'medium',
        start_date     DATE NOT NULL,
        end_date       DATE NOT NULL,
        material_type  ENUM('none','chapters','slides','pages','pdf') DEFAULT 'none',
        material_count INT DEFAULT NULL,
        ai_plan        LONGTEXT,
        created_at     DATETIME DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""")

    c.execute("""CREATE TABLE IF NOT EXISTS checklist(
        id         INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
        subject_id INT UNSIGNED NOT NULL,
        task_date  DATE NOT NULL,
        task_text  TEXT NOT NULL,
        status     ENUM('pending','done','forgotten','recovered') DEFAULT 'pending',
        FOREIGN KEY(subject_id) REFERENCES subjects(id) ON DELETE CASCADE
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""")

    c.execute("""CREATE TABLE IF NOT EXISTS reset_tokens(
        id      INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
        email   VARCHAR(120),
        token   VARCHAR(128) UNIQUE,
        expires DATETIME
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""")

    db.commit(); c.close(); db.close()

# ── HELPERS ────────────────────────────────────────────────────────────────────
def get_user_subjects(uid):
    db = get_db(); c = db.cursor(dictionary=True)
    c.execute("""
        SELECT s.*,
               COUNT(c.id)                                   AS total_tasks,
               COALESCE(SUM(c.status IN ('done','recovered')), 0) AS done_tasks,
               COALESCE(SUM(c.status = 'forgotten'), 0)           AS forgotten_tasks,
               ROUND(COALESCE(SUM(c.status IN ('done','recovered')), 0)
                     / NULLIF(COUNT(c.id),0)*100, 1)         AS progress_pct,
               DATEDIFF(s.end_date, CURDATE())               AS days_remaining
        FROM subjects s
        LEFT JOIN checklist c ON c.subject_id = s.id
        WHERE s.user_id = %s
        GROUP BY s.id
        ORDER BY s.priority ASC, s.end_date ASC
    """, (uid,))
    rows = c.fetchall(); c.close(); db.close()
    return rows

def get_today_tasks(uid):
    today = date.today().isoformat()
    db = get_db(); c = db.cursor(dictionary=True)
    c.execute("""
        SELECT c.*, s.name AS subject_name, s.priority, s.difficulty
        FROM checklist c
        JOIN subjects s ON s.id = c.subject_id
        WHERE s.user_id = %s AND c.task_date = %s
        ORDER BY s.priority ASC, c.id ASC
    """, (uid, today))
    rows = c.fetchall(); c.close(); db.close()
    return rows

def get_forgotten_tasks(uid):
    """
    Returns tasks that were pending on PAST days (not today).
    Also marks them as 'forgotten' in DB.
    TODAY's pending tasks are NEVER touched — user still has time to check them.
    """
    today = date.today().isoformat()
    db = get_db(); c = db.cursor(dictionary=True)
    # strict < today means today's tasks are completely safe
    c.execute("""
        SELECT c.*, s.name AS subject_name
        FROM checklist c
        JOIN subjects s ON s.id = c.subject_id
        WHERE s.user_id = %s
          AND c.task_date < %s
          AND c.status = 'pending'
        ORDER BY c.task_date DESC, s.priority ASC
        LIMIT 30
    """, (uid, today))
    rows = c.fetchall()
    if rows:
        ids = [r["id"] for r in rows]
        fmt = ",".join(["%s"] * len(ids))
        db2 = get_db(); c2 = db2.cursor()
        # Only mark past-day pending tasks as forgotten
        c2.execute(
            f"UPDATE checklist SET status='forgotten' WHERE id IN ({fmt})",
            ids
        )
        db2.commit(); c2.close(); db2.close()
    c.close(); db.close()
    return rows

def get_user_daily_hours(uid):
    db = get_db(); c = db.cursor(dictionary=True)
    c.execute("SELECT daily_hours FROM users WHERE id=%s", (uid,))
    row = c.fetchone(); c.close(); db.close()
    return float(row["daily_hours"]) if row else 4.0

# ═══════════════════════════════════════════════════════════════════════════════
#  ROUTES
# ═══════════════════════════════════════════════════════════════════════════════

@app.route("/")
def index():
    return render_template("index.html", lang=session.get("lang", "en"))

@app.route("/set_lang/<lang>")
def set_lang(lang):
    session["lang"] = lang if lang in ("en", "so") else "en"
    return redirect(request.referrer or url_for("index"))

# ── REGISTER ───────────────────────────────────────────────────────────────────
@app.route("/register", methods=["GET", "POST"])
def register():
    lang = session.get("lang", "en")
    if "user_id" in session: return redirect(url_for("dashboard"))
    error = None
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email    = request.form.get("email", "").strip()
        password = request.form.get("password", "")
        daily_h  = 4.0  # default — user can change in profile
        try:
            db = get_db(); c = db.cursor()
            c.execute(
                "INSERT INTO users(username,email,password,lang,daily_hours) VALUES(%s,%s,%s,%s,%s)",
                (username, email, hash_pw(password), lang, daily_h)
            )
            db.commit(); new_id = c.lastrowid; c.close(); db.close()
            session["user_id"]     = new_id
            session["username"]    = username
            session["lang"]        = lang
            session["avatar"]      = None
            session["daily_hours"] = daily_h
            return redirect(url_for("dashboard"))
        except mysql.connector.IntegrityError:
            error = ("Username or email already exists."
                     if lang == "en" else "Magaca ama iimaylku horay u jirtaa.")
        except Exception as e:
            error = str(e)
    return render_template("register.html", lang=lang, error=error)

# ── LOGIN ──────────────────────────────────────────────────────────────────────
@app.route("/login", methods=["GET", "POST"])
def login():
    lang = session.get("lang", "en")
    if "user_id" in session: return redirect(url_for("dashboard"))
    error = None
    if request.method == "POST":
        identifier = request.form.get("identifier", "").strip()
        password   = request.form.get("password", "")
        db = get_db(); c = db.cursor(dictionary=True)
        c.execute("SELECT * FROM users WHERE email=%s OR username=%s",
                  (identifier, identifier))
        user = c.fetchone(); c.close(); db.close()
        if user and user["password"] == hash_pw(password):
            session["user_id"]     = user["id"]
            session["username"]    = user["username"]
            session["lang"]        = user["lang"]
            session["avatar"]      = user["avatar"]
            session["daily_hours"] = float(user.get("daily_hours") or 4.0)
            return redirect(url_for("dashboard"))
        error = ("Invalid credentials."
                 if lang == "en" else "Macluumaadka saxda ma aha.")
    return render_template("login.html", lang=lang, error=error)

@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))

# ── FORGOT PASSWORD ────────────────────────────────────────────────────────────
FORGOT_HTML = """
{% extends 'base.html' %}
{% block title %}Forgot Password – ASSP{% endblock %}
{% block content %}
<div class="auth-wrapper"><div class="auth-card">
  <div class="auth-icon">🔑</div>
  <h2 class="auth-title">{% if lang=='so' %}Dib u Dejinta Furaha{% else %}Reset Password{% endif %}</h2>
  <p class="auth-sub">{% if lang=='so' %}Geli iimaylkaaga si aanu kuu soo dirno xiriiriyaha{% else %}Enter your email and we'll generate a reset link{% endif %}</p>
  {% if sent %}
    <div style="background:rgba(16,185,129,.1);border:1px solid rgba(16,185,129,.3);border-radius:12px;padding:1.25rem;margin:1rem 0;text-align:center">
      <div style="font-size:2rem;color:#10b981;margin-bottom:.5rem"><i class="fa fa-circle-check"></i></div>
      <div style="font-weight:700;color:#34d399;margin-bottom:.5rem">{% if lang=='so' %}Xiriiriye la abuuray!{% else %}Reset link ready!{% endif %}</div>
      <p style="font-size:.8rem;color:var(--text2);margin-bottom:.85rem">{% if lang=='so' %}(Dev mode) Gujiso xiriiriyaha:{% else %}(Dev mode) Click the link below:{% endif %}</p>
      <a href="{{ msg }}" style="display:flex;align-items:flex-start;gap:.5rem;background:rgba(99,102,241,.1);border:1px solid rgba(99,102,241,.3);border-radius:10px;padding:.7rem .9rem;color:var(--primary2);font-size:.75rem;word-break:break-all;text-align:left">
        <i class="fa fa-link" style="flex-shrink:0;margin-top:.15rem"></i><span>{{ msg }}</span>
      </a>
    </div>
    <a href="{{ url_for('login') }}" class="btn-submit" style="text-decoration:none;display:flex;margin-top:1rem"><i class="fa fa-right-to-bracket"></i>{% if lang=='so' %}Ku Noqo Galitaanka{% else %}Back to Login{% endif %}</a>
  {% elif no_user %}
    <div class="alert alert-error"><i class="fa fa-triangle-exclamation"></i> {% if lang=='so' %}Iimaylkaan nidaamka ka ma helin.{% else %}No account found with that email.{% endif %}</div>
    <form method="POST" class="auth-form">
      <div class="form-group"><label>Email</label><div class="input-wrap"><i class="fa fa-envelope"></i><input type="email" name="email" required autofocus placeholder="you@email.com"/></div></div>
      <button type="submit" class="btn-submit"><i class="fa fa-paper-plane"></i> {% if lang=='so' %}Dir Xiriiriyaha{% else %}Send Reset Link{% endif %}</button>
    </form>
  {% else %}
    <form method="POST" class="auth-form">
      <div class="form-group"><label>{% if lang=='so' %}Iimaylkaaga{% else %}Email Address{% endif %}</label><div class="input-wrap"><i class="fa fa-envelope"></i><input type="email" name="email" required autofocus placeholder="you@email.com"/></div></div>
      <button type="submit" class="btn-submit"><i class="fa fa-paper-plane"></i> {% if lang=='so' %}Dir Xiriiriyaha{% else %}Send Reset Link{% endif %}</button>
    </form>
    <p class="auth-link"><a href="{{ url_for('login') }}"><i class="fa fa-arrow-left"></i> {% if lang=='so' %}Ku Noqo Galitaanka{% else %}Back to Login{% endif %}</a></p>
  {% endif %}
</div></div>
{% endblock %}
"""

@app.route("/forgot_password", methods=["GET", "POST"])
def forgot_password():
    lang    = session.get("lang", "en")
    sent    = False
    no_user = False
    msg     = None
    if request.method == "POST":
        email = request.form.get("email", "").strip()
        db = get_db(); c = db.cursor(dictionary=True)
        c.execute("SELECT id FROM users WHERE email=%s", (email,))
        user = c.fetchone(); c.close(); db.close()
        if user:
            token = secrets.token_urlsafe(48)
            exp   = datetime.now() + timedelta(hours=1)
            db    = get_db(); c = db.cursor()
            c.execute("DELETE FROM reset_tokens WHERE email=%s", (email,))
            c.execute("INSERT INTO reset_tokens(email,token,expires) VALUES(%s,%s,%s)",
                      (email, token, exp))
            db.commit(); c.close(); db.close()
            msg  = url_for("reset_password", token=token, _external=True)
            sent = True
        else:
            no_user = True
    return render_template_string(FORGOT_HTML, lang=lang, msg=msg, sent=sent, no_user=no_user)

# ── RESET PASSWORD ─────────────────────────────────────────────────────────────
RESET_HTML = """
{% extends 'base.html' %}
{% block title %}Reset Password – ASSP{% endblock %}
{% block content %}
<div class="auth-wrapper"><div class="auth-card">
  <div class="auth-icon">🔒</div>
  {% if expired %}
    <h2 class="auth-title" style="color:#f87171">{% if lang=='so' %}Xiriiriyaha Dhacay{% else %}Link Expired{% endif %}</h2>
    <div class="alert alert-error"><i class="fa fa-clock"></i> {% if lang=='so' %}Xiriiriyahan waa dhacay. Cusub codso.{% else %}This link has expired. Please request a new one.{% endif %}</div>
    <a href="{{ url_for('forgot_password') }}" class="btn-submit" style="text-decoration:none;display:flex;margin-top:1rem"><i class="fa fa-rotate-left"></i> {% if lang=='so' %}Codso Cusub{% else %}Request New Link{% endif %}</a>
  {% elif success %}
    <h2 class="auth-title" style="color:#10b981">{% if lang=='so' %}Furaha Waa La Bedelay!{% else %}Password Updated!{% endif %}</h2>
    <div class="alert alert-success"><i class="fa fa-circle-check"></i> {% if lang=='so' %}Furaha cusub waa la kaydiyo.{% else %}Your new password has been saved.{% endif %}</div>
    <a href="{{ url_for('login') }}" class="btn-submit" style="text-decoration:none;display:flex;margin-top:1rem"><i class="fa fa-right-to-bracket"></i> {% if lang=='so' %}Gal Akoonkaaga{% else %}Go to Login{% endif %}</a>
  {% else %}
    <h2 class="auth-title">{% if lang=='so' %}Fur Cusub Abuur{% else %}Create New Password{% endif %}</h2>
    {% if error %}<div class="alert alert-error"><i class="fa fa-triangle-exclamation"></i> {{ error }}</div>{% endif %}
    <form method="POST" class="auth-form" id="rpForm">
      <div class="form-group">
        <label>{% if lang=='so' %}Furaha Cusub{% else %}New Password{% endif %}</label>
        <div class="input-wrap"><i class="fa fa-lock"></i><input type="password" name="password" id="np1" required minlength="6" placeholder="••••••••" autofocus/>
          <button type="button" class="eye-btn" onclick="togglePw('np1',this)"><i class="fa fa-eye"></i></button>
        </div>
      </div>
      <div class="form-group">
        <label>{% if lang=='so' %}Xaqiiji Furaha{% else %}Confirm Password{% endif %}</label>
        <div class="input-wrap"><i class="fa fa-lock"></i><input type="password" name="confirm" id="np2" required placeholder="••••••••"/>
          <button type="button" class="eye-btn" onclick="togglePw('np2',this)"><i class="fa fa-eye"></i></button>
        </div>
        <div id="matchMsg" style="font-size:.75rem;margin-top:.3rem"></div>
      </div>
      <button type="submit" class="btn-submit"><i class="fa fa-check"></i> {% if lang=='so' %}Kaydi Furaha{% else %}Save Password{% endif %}</button>
    </form>
    <script>
    document.getElementById('np2').addEventListener('input',function(){
      var p1=document.getElementById('np1').value,msg=document.getElementById('matchMsg');
      if(!this.value){msg.textContent='';return;}
      var ok=this.value===p1;
      msg.textContent=ok?'✓ Passwords match':'✗ Does not match';
      msg.style.color=ok?'#10b981':'#ef4444';
    });
    document.getElementById('rpForm').addEventListener('submit',function(e){
      if(document.getElementById('np1').value!==document.getElementById('np2').value){
        e.preventDefault();alert('Passwords do not match');
      }
    });
    </script>
  {% endif %}
</div></div>
{% endblock %}
"""

@app.route("/reset_password/<token>", methods=["GET", "POST"])
def reset_password(token):
    lang    = session.get("lang", "en")
    error   = None
    success = False
    db = get_db(); c = db.cursor(dictionary=True)
    c.execute("SELECT * FROM reset_tokens WHERE token=%s AND expires > NOW()", (token,))
    rec = c.fetchone(); c.close(); db.close()
    if not rec:
        return render_template_string(RESET_HTML, lang=lang, expired=True, success=False, error=None)
    if request.method == "POST":
        pw      = request.form.get("password", "")
        confirm = request.form.get("confirm", "")
        if pw != confirm:
            error = "Passwords do not match." if lang == "en" else "Furaha lama waafajin."
        elif len(pw) < 6:
            error = "Min 6 characters." if lang == "en" else "Ugu yaraan 6 xaraf."
        else:
            db = get_db(); c = db.cursor()
            c.execute("UPDATE users SET password=%s WHERE email=%s", (hash_pw(pw), rec["email"]))
            c.execute("DELETE FROM reset_tokens WHERE token=%s", (token,))
            db.commit(); c.close(); db.close()
            return render_template_string(RESET_HTML, lang=lang, expired=False, success=True, error=None)
    return render_template_string(RESET_HTML, lang=lang, expired=False, success=False, error=error)

# ── PROFILE ────────────────────────────────────────────────────────────────────
@app.route("/profile", methods=["GET", "POST"])
@login_required
def profile():
    lang = session.get("lang", "en"); uid = session["user_id"]
    msg  = None; error = None

    if request.method == "POST":
        action = request.form.get("action", "")

        if action == "upload_avatar":
            file = request.files.get("avatar")
            if file and allowed_file(file.filename):
                ext      = file.filename.rsplit(".", 1)[1].lower()
                filename = secure_filename(f"user_{uid}.{ext}")
                path     = os.path.join(app.config["UPLOAD_FOLDER"], filename)
                file.save(path)
                db = get_db(); c = db.cursor()
                c.execute("UPDATE users SET avatar=%s WHERE id=%s", (filename, uid))
                db.commit(); c.close(); db.close()
                session["avatar"] = filename
                msg = ("Profile picture updated!"
                       if lang == "en" else "Sawirka waa la cusbooneysiiyay!")
            else:
                error = ("Invalid file." if lang == "en" else "Faylka khaldan.")

        elif action == "change_password":
            db = get_db(); c = db.cursor(dictionary=True)
            c.execute("SELECT password FROM users WHERE id=%s", (uid,))
            row = c.fetchone(); c.close(); db.close()
            old = request.form.get("old_password", "")
            new = request.form.get("new_password", "")
            if row and row["password"] == hash_pw(old):
                db = get_db(); c = db.cursor()
                c.execute("UPDATE users SET password=%s WHERE id=%s",
                          (hash_pw(new), uid))
                db.commit(); c.close(); db.close()
                msg = ("Password changed!" if lang == "en" else "Furaha waa la bedelay!")
            else:
                error = ("Wrong current password."
                         if lang == "en" else "Furaha hadda jira khaldan.")

        elif action == "remove_avatar":
            # Fetch current avatar FIRST before any update
            db = get_db(); c = db.cursor(dictionary=True)
            c.execute("SELECT avatar FROM users WHERE id=%s", (uid,))
            cur = c.fetchone(); c.close(); db.close()
            old_avatar = cur.get("avatar") if cur else None

            db = get_db(); c = db.cursor()
            c.execute("UPDATE users SET avatar=NULL WHERE id=%s", (uid,))
            db.commit(); c.close(); db.close()
            session["avatar"] = None
            if old_avatar:
                old_path = _os.path.join(app.config["UPLOAD_FOLDER"], old_avatar)
                if _os.path.exists(old_path):
                    _os.remove(old_path)
            msg = ("Profile picture removed!" if lang == "en" else "Sawirka waa la tirtirray!")

        elif action == "update_hours":
            dh = float(request.form.get("daily_hours", 4))
            db = get_db(); c = db.cursor()
            c.execute("UPDATE users SET daily_hours=%s WHERE id=%s", (dh, uid))
            db.commit(); c.close(); db.close()
            session["daily_hours"] = dh
            msg = ("Daily hours updated!"
                   if lang == "en" else "Saacadaha maalinta waa la cusbooneysiiyay!")

    db = get_db(); c = db.cursor(dictionary=True)
    c.execute("SELECT * FROM users WHERE id=%s", (uid,))
    user = c.fetchone(); c.close(); db.close()
    return render_template("profile.html", lang=lang, user=user,
                           msg=msg, error=error)

# ── SETUP ──────────────────────────────────────────────────────────────────────
@app.route("/setup", methods=["GET", "POST"])
@login_required
def setup():
    lang        = session.get("lang", "en")
    uid         = session["user_id"]
    total_hours = get_user_daily_hours(uid)

    if request.method == "POST":
        today      = date.today()
        names      = request.form.getlist("name[]")
        types      = request.form.getlist("type[]")
        priorities = request.form.getlist("priority[]")
        diffs      = request.form.getlist("difficulty[]")
        starts     = request.form.getlist("start_date[]")
        ends       = request.form.getlist("end_date[]")
        mat_types  = request.form.getlist("material_type[]")
        mat_counts = request.form.getlist("material_count[]")

        def safe_get(lst, i, default=""):
            """Safely get list item, return default if index out of range."""
            try:
                return lst[i]
            except IndexError:
                return default

        errors = []; subjects_data = []
        for i in range(len(names)):
            name = names[i].strip() if i < len(names) else ""
            if not name: continue

            # Safe access to all form arrays
            subject_type  = safe_get(types,      i, "exam")
            priority_raw  = safe_get(priorities, i, "3")
            difficulty    = safe_get(diffs,      i, "medium")
            start_raw     = safe_get(starts,     i, "")
            end_raw       = safe_get(ends,       i, "")
            mat_type      = safe_get(mat_types,  i, "none")
            mat_count_raw = safe_get(mat_counts, i, "").strip()

            # Validate priority
            try:
                priority = int(priority_raw) if priority_raw else 3
                priority = max(1, min(5, priority))
            except (ValueError, TypeError):
                priority = 3

            # Validate dates
            try:
                sd = datetime.strptime(start_raw, "%Y-%m-%d").date()
                ed = datetime.strptime(end_raw,   "%Y-%m-%d").date()
            except (ValueError, TypeError):
                errors.append(f"'{name}': Invalid dates."); continue

            if sd < today:
                errors.append(f"'{name}': Start date cannot be in the past.")
                continue
            if ed <= sd:
                errors.append(f"'{name}': End date must be after start date.")
                continue

            # Material count
            try:
                mc = int(mat_count_raw) if mat_count_raw else None
            except ValueError:
                mc = None

            subjects_data.append({
                "name":           name,
                "type":           subject_type,
                "priority":       priority,
                "difficulty":     difficulty,
                "start_date":     start_raw,
                "end_date":       end_raw,
                "material_type":  mat_type,
                "material_count": mc,
            })

        if errors:
            return render_template("setup.html", lang=lang,
                                   errors=errors, total_hours=total_hours)
        if not subjects_data:
            return render_template("setup.html", lang=lang,
                                   errors=["Add at least one subject."],
                                   total_hours=total_hours)

        # Sort by priority
        subjects_data.sort(key=lambda x: x["priority"])

        # Calculate weight-based hours per subject for AI prompt
        diff_map = {"hard": 3, "medium": 2, "easy": 1}

        def weight(s):
            p = 6 - s["priority"]
            d = diff_map.get(s["difficulty"], 2)
            return max(p * d, 1)

        weights   = [weight(s) for s in subjects_data]
        total_w   = sum(weights) or 1

        db = get_db(); c = db.cursor()
        for i, s in enumerate(subjects_data):
            allocated = round(total_hours * weights[i] / total_w, 1)
            mat_info  = ""
            if s["material_type"] != "none" and s["material_count"]:
                mat_info = f", {s['material_count']} {s['material_type']}"

            prompt = f"""
Create a daily study schedule for:
Subject: {s['name']}
Type: {s['type']}, Priority: {s['priority']}/5, Difficulty: {s['difficulty']}
Allocated daily hours: {allocated}h (out of total {total_hours}h/day)
From: {s['start_date']} to {s['end_date']}{mat_info}

Rules:
- Priority 1 = most important, gets more intensive tasks
- Hard difficulty = break into smaller chunks per day
- Spread tasks evenly across all dates from start to end
- Each task should be specific and actionable
- Return ONLY a valid JSON array: [{{"date":"YYYY-MM-DD","task":"description"}}]
- No markdown, no extra text
"""
            ai_plan = ask_ai(prompt, lang)

            c.execute("""INSERT INTO subjects
                (user_id,name,type,priority,difficulty,
                 start_date,end_date,material_type,material_count,ai_plan)
                VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                (uid, s["name"], s["type"], s["priority"],
                 s["difficulty"], s["start_date"], s["end_date"],
                 s["material_type"], s["material_count"], ai_plan))
            subject_id = c.lastrowid

            try:
                tasks = json.loads(clean_json(ai_plan))
                for t in tasks:
                    c.execute(
                        "INSERT INTO checklist(subject_id,task_date,task_text) VALUES(%s,%s,%s)",
                        (subject_id, t["date"], t["task"])
                    )
            except Exception as e:
                print(f"AI parse error [{s['name']}]: {e}")

        db.commit(); c.close(); db.close()
        return redirect(url_for("dashboard"))

    return render_template("setup.html", lang=lang, errors=[],
                           total_hours=total_hours)

# ── EDIT SUBJECT ───────────────────────────────────────────────────────────────
@app.route("/subject/edit/<int:sid>", methods=["GET", "POST"])
@login_required
def edit_subject(sid):
    lang = session.get("lang", "en"); uid = session["user_id"]
    db = get_db(); c = db.cursor(dictionary=True)
    c.execute("SELECT * FROM subjects WHERE id=%s AND user_id=%s", (sid, uid))
    subj = c.fetchone(); c.close(); db.close()
    if not subj: return "Not found", 404

    if request.method == "POST":
        today = date.today()
        sd    = datetime.strptime(request.form["start_date"], "%Y-%m-%d").date()
        ed    = datetime.strptime(request.form["end_date"],   "%Y-%m-%d").date()
        errors = []
        if sd < today: errors.append("Start date cannot be in the past.")
        if ed <= sd:   errors.append("End date must be after start date.")
        if errors:
            return render_template("edit_subject.html",
                                   lang=lang, subj=subj, errors=errors)
        mc = request.form.get("material_count", "").strip()
        mc = int(mc) if mc else None
        db = get_db(); c = db.cursor()
        c.execute("""UPDATE subjects SET
                     name=%s, type=%s, priority=%s, difficulty=%s,
                     start_date=%s, end_date=%s,
                     material_type=%s, material_count=%s
                     WHERE id=%s AND user_id=%s""",
                  (request.form["name"], request.form["type"],
                   int(request.form["priority"]), request.form["difficulty"],
                   request.form["start_date"], request.form["end_date"],
                   request.form["material_type"], mc, sid, uid))
        db.commit(); c.close(); db.close()
        return redirect(url_for("dashboard"))

    return render_template("edit_subject.html", lang=lang, subj=subj, errors=[])

# ── DELETE SUBJECT ─────────────────────────────────────────────────────────────
@app.route("/subject/delete/<int:sid>", methods=["POST"])
@login_required
def delete_subject(sid):
    uid = session["user_id"]
    db = get_db(); c = db.cursor()
    c.execute("DELETE FROM subjects WHERE id=%s AND user_id=%s", (sid, uid))
    db.commit(); c.close(); db.close()
    return redirect(url_for("dashboard"))

# ── DASHBOARD ──────────────────────────────────────────────────────────────────
@app.route("/dashboard")
@login_required
def dashboard():
    lang        = session.get("lang", "en")
    uid         = session["user_id"]
    total_hours = get_user_daily_hours(uid)

    subjects    = get_user_subjects(uid)
    subjects    = allocate_daily_hours(subjects, total_hours)
    today_tasks = get_today_tasks(uid)
    forgotten   = get_forgotten_tasks(uid)

    # Weighted overall progress
    if subjects:
        total_w     = sum(max(6 - s["priority"], 1) for s in subjects)
        overall_pct = round(
            sum(max(6 - s["priority"], 1) * (s["progress_pct"] or 0)
                for s in subjects) / total_w
        ) if total_w else 0
    else:
        overall_pct = 0

    # Today's progress for the quote
    today_done  = sum(1 for t in today_tasks if t["status"] in ("done", "recovered"))
    today_total = len(today_tasks)

    quote = ""
    if subjects:
        quote = progress_quote(
            lang, overall_pct,
            today_done, today_total,
            session["username"]
        )

    # Group today_tasks by subject
    tasks_by_subject = {}
    for t in today_tasks:
        sn = t["subject_name"]
        if sn not in tasks_by_subject:
            tasks_by_subject[sn] = {"priority": t["priority"],
                                    "difficulty": t["difficulty"],
                                    "tasks": []}
        tasks_by_subject[sn]["tasks"].append(t)

    active_subjects = [s for s in subjects if s.get("allocated_hours", 0) > 0]

    return render_template("dashboard.html",
        lang=lang,
        username=session["username"],
        avatar=session.get("avatar"),
        subjects=subjects,
        active_subjects=active_subjects,
        tasks_by_subject=tasks_by_subject,
        today_tasks=today_tasks,
        forgotten=forgotten,
        overall_pct=overall_pct,
        quote=quote,
        total_hours=total_hours,
    )

# ── TOGGLE / RECOVER ──────────────────────────────────────────────────────────
@app.route("/task/toggle/<int:tid>", methods=["POST"])
@login_required
def toggle_task(tid):
    db = get_db(); c = db.cursor(dictionary=True)
    c.execute("SELECT status FROM checklist WHERE id=%s", (tid,))
    row = c.fetchone()
    if row:
        ns = "pending" if row["status"] in ("done", "recovered") else "done"
        c.execute("UPDATE checklist SET status=%s WHERE id=%s", (ns, tid))
        db.commit()
    c.close(); db.close()
    return jsonify({"ok": True})

@app.route("/task/recover/<int:tid>", methods=["POST"])
@login_required
def recover_task(tid):
    db = get_db(); c = db.cursor()
    c.execute("UPDATE checklist SET status='recovered' WHERE id=%s", (tid,))
    db.commit(); c.close(); db.close()
    return jsonify({"ok": True})

# ── REOPTIMIZE ─────────────────────────────────────────────────────────────────
@app.route("/task/add", methods=["POST"])
@login_required
def add_task():
    uid        = session["user_id"]
    subject_id = request.form.get("subject_id", "").strip()
    task_text  = request.form.get("task_text", "").strip()
    if not task_text or not subject_id:
        return redirect(url_for("dashboard"))
    # Verify subject belongs to user
    db = get_db(); c = db.cursor(dictionary=True)
    c.execute("SELECT id FROM subjects WHERE id=%s AND user_id=%s", (subject_id, uid))
    subj = c.fetchone(); c.close(); db.close()
    if not subj:
        return redirect(url_for("dashboard"))
    task_date = date.today().isoformat()
    db = get_db(); c = db.cursor()
    c.execute("INSERT INTO checklist(subject_id,task_date,task_text) VALUES(%s,%s,%s)",
              (subject_id, task_date, task_text))
    db.commit(); c.close(); db.close()
    return redirect(url_for("dashboard"))

@app.route("/task/delete/<int:tid>", methods=["POST"])
@login_required
def delete_task(tid):
    uid = session["user_id"]
    db = get_db(); c = db.cursor()
    c.execute("""DELETE checklist FROM checklist
                 JOIN subjects ON subjects.id = checklist.subject_id
                 WHERE checklist.id=%s AND subjects.user_id=%s""", (tid, uid))
    db.commit(); c.close(); db.close()
    return jsonify({"ok": True})


@app.route("/reoptimize/<int:sid>", methods=["POST"])
@login_required
def reoptimize(sid):
    lang        = session.get("lang", "en")
    uid         = session["user_id"]
    total_hours = get_user_daily_hours(uid)

    db = get_db(); c = db.cursor(dictionary=True)
    c.execute("SELECT * FROM subjects WHERE id=%s AND user_id=%s", (sid, uid))
    subj = c.fetchone()
    if not subj:
        c.close(); db.close()
        return jsonify({"error": "Not found"}), 404

    c.execute("""SELECT * FROM checklist
                 WHERE subject_id=%s AND status IN ('pending','forgotten')
                 AND task_date < CURDATE()""", (sid,))
    missed = c.fetchall()

    if missed:
        summary = "; ".join(
            [f"{m['task_date']}: {str(m['task_text'])[:50]}" for m in missed]
        )
        prompt = f"""
Student missed tasks for '{subj['name']}': {summary}
Redistribute from today ({date.today()}) to {subj['end_date']}.
Daily hours available for this subject: {total_hours}h total (shared with other subjects).
Difficulty: {subj['difficulty']}, Priority: {subj['priority']}
Return ONLY JSON: [{{"date":"YYYY-MM-DD","task":"..."}}]
"""
        new_plan = ask_ai(prompt, lang)
        try:
            tasks = json.loads(clean_json(new_plan))
            c2    = db.cursor()
            c2.execute("""DELETE FROM checklist WHERE subject_id=%s
                          AND status IN ('pending','forgotten')
                          AND task_date >= CURDATE()""", (sid,))
            for t in tasks:
                c2.execute(
                    "INSERT INTO checklist(subject_id,task_date,task_text) VALUES(%s,%s,%s)",
                    (sid, t["date"], t["task"])
                )
            db.commit(); c2.close()
        except Exception as e:
            print(f"Reoptimize error: {e}")

    c.close(); db.close()
    msg = ("Jadwalka waa dib loo habeeyay!"
           if lang == "so" else "Schedule reoptimized successfully!")
    return jsonify({"ok": True, "message": msg})

# ── REPORTS ────────────────────────────────────────────────────────────────────
@app.route("/reports")
@login_required
def reports():
    lang        = session.get("lang", "en")
    uid         = session["user_id"]
    total_hours = get_user_daily_hours(uid)
    subjects    = get_user_subjects(uid)
    subjects    = allocate_daily_hours(subjects, total_hours)

    # Build weekly data per subject (last 7 days done count)
    today = date.today()
    for s in subjects:
        db = get_db(); c = db.cursor(dictionary=True)
        c.execute("""
            SELECT task_date, COUNT(*) as total,
                   SUM(status IN ('done','recovered')) as done
            FROM checklist
            WHERE subject_id=%s
              AND task_date >= DATE_SUB(CURDATE(), INTERVAL 7 DAY)
            GROUP BY task_date
            ORDER BY task_date ASC
        """, (s["id"],))
        s["weekly_data"] = c.fetchall()
        c.close(); db.close()

    return render_template("reports.html", lang=lang, subjects=subjects,
                           total_hours=total_hours,
                           username=session["username"],
                           avatar=session.get("avatar"))


if __name__ == "__main__":
    init_db()
    app.run(debug=True)