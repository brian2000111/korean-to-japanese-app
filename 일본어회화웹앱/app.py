"""
Local development runner.
Loads .env, mounts the same Flask app used by Vercel, and serves index.html.
"""
import os
from pathlib import Path
from dotenv import load_dotenv
from flask import send_from_directory

load_dotenv()

# Allow bigger uploads in local dev (Vercel still caps at ~4.5MB on serverless)
os.environ.setdefault("MAX_UPLOAD_MB", "100")

from api.index import app  # noqa: E402

ROOT = Path(__file__).resolve().parent

@app.route("/")
def _root():
    return send_from_directory(str(ROOT), "index.html")

if __name__ == "__main__":
    port = int(os.getenv("PORT", "5000"))
    print("\n>> http://localhost:" + str(port) + "  (Ctrl+C to stop)\n")
    app.run(host="0.0.0.0", port=port, debug=True)
