import os
from pathlib import Path

from dotenv import load_dotenv

_env_path = Path(__file__).resolve().parent / ".env"
load_dotenv(_env_path)
if not os.environ.get("MONGODB_URI"):
    load_dotenv()

from flask import Flask
from app.routes import register_routes

app = Flask(__name__, static_folder="static", template_folder="templates")
app.config["MAX_CONTENT_LENGTH"] = 50 * 1024 * 1024
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-secret-change-in-production")


@app.before_request
def _ensure_env_loaded():
    if not os.environ.get("MONGODB_URI") or not os.environ.get("VOYAGE_API_KEY"):
        load_dotenv(Path(__file__).resolve().parent / ".env")
        load_dotenv()


register_routes(app)

if __name__ == "__main__":
    port = int(os.environ.get("PORT") or os.environ.get("port") or 5000)
    app.run(host="0.0.0.0", port=port, debug=os.environ.get("FLASK_DEBUG", "0") == "1")
