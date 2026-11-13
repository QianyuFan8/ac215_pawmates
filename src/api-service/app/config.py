import os
from zoneinfo import ZoneInfo

DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://betterpaws:betterpaws@localhost:5432/betterpaws")

# --- Google Cloud ---
GCP_PROJECT = os.getenv("GOOGLE_CLOUD_PROJECT", "")
STORAGE_BACKEND = os.getenv("STORAGE_BACKEND", "local")        # local | gcs
LOCAL_STORAGE_DIR = os.getenv("LOCAL_STORAGE_DIR", "/var/betterpaws/storage")
GCS_BUCKET = os.getenv("GCS_BUCKET", "betterpaws-local")         # one bucket, prefixes audio/ reports/ kb/ dvc/
GCS_BUCKET_AUDIO = os.getenv("GCS_BUCKET_AUDIO", GCS_BUCKET)
GCS_BUCKET_FILES = os.getenv("GCS_BUCKET_FILES", GCS_BUCKET)

# Speech-to-Text v2
STT_BACKEND = os.getenv("STT_BACKEND", "none")                 # google | none (typed notes only)
STT_LOCATION = os.getenv("STT_LOCATION", "global")             # chirp_2 needs a region, e.g. us-central1
STT_MODEL = os.getenv("STT_MODEL", "long")                      # long | short | chirp_2 ...
STT_LANGUAGE = os.getenv("STT_LANGUAGE", "en-US")
STT_PHRASES = [p.strip() for p in os.getenv(
    "STT_PHRASES",
    "Mimi,renal diet,subcutaneous fluids,sub-Q,milliliters,litter box,clumps,vomit,threw up,foam,bile,appetite,baby scale",
).split(",") if p.strip()]

RAG_URL = os.getenv("RAG_URL", "http://localhost:8002")
# a cold bp-rag on Cloud Run needs ~20 s to start (12 s container + 8 s model warm-up) before it answers;
# kept below the web app's 45 s Ask timeout so the user sees our message, not a browser abort
RAG_TIMEOUT_S = float(os.getenv("RAG_TIMEOUT_S", "40"))

LLM_BASE_URL = os.getenv("LLM_BASE_URL", "https://api.openai.com/v1")
LLM_API_KEY = os.getenv("LLM_API_KEY", "")
LLM_MODEL = os.getenv("LLM_MODEL", "gpt-4o-mini")
# visit-report summary: counts+llm = the count sentence + an LLM paragraph on trends when an LLM is configured
# (default) | counts = the count sentence only
REPORT_SUMMARY = os.getenv("REPORT_SUMMARY", "counts+llm")

# who the caller is (app/access.py, app/signin.py):
#   demo   = the caller says who they are (X-User-Id header / bp_user cookie from the user switcher), else DEMO_USER_ID
#   google = Sign in with Google -> a signed session cookie; X-User-Id and bp_user are ignored
AUTH_MODE = os.getenv("AUTH_MODE", "demo")
DEMO_USER_ID = os.getenv("DEMO_USER_ID", "u_rita")
GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID", "")            # OAuth 2.0 web client id (not a secret)
SESSION_SECRET = os.getenv("SESSION_SECRET", "")                # HMAC key for the session cookie (Secret Manager)
SESSION_DAYS = int(os.getenv("SESSION_DAYS", "14"))
SESSION_COOKIE_SECURE = os.getenv("SESSION_COOKIE_SECURE", "1") == "1"   # 0 only for plain-http local runs
# google mode: also offer "try the demo as Rita / Dan / ..." (seeded users with is_demo only)
DEMO_LOGIN = os.getenv("DEMO_LOGIN", "1") == "1"

TZ = ZoneInfo(os.getenv("APP_TZ", "America/New_York"))
DATA_DIR = os.getenv("DATA_DIR", "/srv/data")
SCHEMA_DIR = os.getenv("SCHEMA_DIR", "/srv/db")
