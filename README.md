# Smart Placement & Internship Portal

An integrated Flask + MySQL 8 web application supporting students from profile creation and AI-assisted resume preparation to JD-based skill-gap analysis and application tracking.

> **Disclaimer:** All match scores, ATS checks, and AI feedback are advisory guidance only, not hiring decisions.

## Tech Stack
- **Backend:** Python 3.10+, Flask, Flask-Login, Flask-WTF (CSRF), Flask-Limiter, SQLAlchemy, Alembic
- **Database & Queue:** MySQL 8, Redis + RQ
- **Frontend:** HTML5, CSS3, JavaScript, Bootstrap 5, Chart.js
- **AI:** Google Gemini API (server-side only; model configured via `GEMINI_MODEL`)

## Phase 1 Setup & Run Instructions

1. **Create and activate a virtual environment:**
   ```bash
   python -m venv .venv
   # Windows PowerShell:
   .venv\Scripts\Activate.ps1
   # Linux/macOS:
   source .venv/bin/activate
   ```

2. **Install dependencies:**
   ```bash
   pip install -r requirements.txt
   ```

3. **Configure environment variables:**
   ```bash
   copy .env.example .env   # or cp .env.example .env on Linux/macOS
   ```
   Edit `.env` with your MySQL 8 `DATABASE_URL`, `SECRET_KEY`, and SMTP settings.

4. **Initialize and run Alembic database migrations:**
   ```bash
   flask --app run.py db init
   flask --app run.py db migrate -m "Initial schema"
   flask --app run.py db upgrade
   ```

5. **Seed an administrator account (optional):**
   ```bash
   flask --app run.py seed-admin --email admin@college.edu --name "Placement Officer"
   ```

6. **Run the development server:**
   ```bash
   python run.py
   ```

7. **Run tests:**
   ```bash
   pytest -v
   ```

8. **Run synthetic evaluation script (Section 10.3-10.4):**
   ```bash
   python -m scripts.evaluate_portal
   ```
