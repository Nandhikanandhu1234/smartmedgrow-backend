import io
import os
from pathlib import Path

import requests
from dotenv import load_dotenv
from flask import Flask, jsonify, request
from flask_cors import CORS
from PIL import Image
from werkzeug.exceptions import RequestEntityTooLarge

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

PLANTNET_API_KEY = os.getenv("PLANTNET_API_KEY", "").strip()
PLANTNET_BASE_URL = "https://my-api.plantnet.org/v2"
MAX_UPLOAD_BYTES = 50 * 1024 * 1024
ALLOWED_MIME_TYPES = {"image/jpeg", "image/png"}

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_BYTES
CORS(app)


@app.errorhandler(RequestEntityTooLarge)
def handle_large_file(_error):
    return jsonify({
        "success": False,
        "error": "Image is too large. Maximum upload size is 50 MB."
    }), 413


@app.route("/", methods=["GET"])
def home():
    return jsonify({"app": "SmartMedgrow", "status": "running"})


@app.route("/health", methods=["GET"])
def health():
    return jsonify({
        "status": "healthy",
        "api_configured": bool(PLANTNET_API_KEY)
    })


def identify_plant_image(endpoint):
    if not PLANTNET_API_KEY:
        return jsonify({
            "success": False,
            "error": "PlantNet API key is missing. Add PLANTNET_API_KEY to the backend .env file."
        }), 500

    image = request.files.get("image")
    if image is None:
        return jsonify({
            "success": False,
            "error": "No image received. Send the file using the multipart field name 'image'."
        }), 400

    if not image.filename:
        return jsonify({"success": False, "error": "Please select an image file."}), 400

    if image.mimetype not in ALLOWED_MIME_TYPES:
        return jsonify({
            "success": False,
            "error": "Unsupported image format. Upload a JPG or PNG image."
        }), 415

    image_bytes = image.read()
    if not image_bytes:
        return jsonify({"success": False, "error": "The uploaded image is empty."}), 400

    try:
        img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
        img.thumbnail((1024, 1024))
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=80)
        image_bytes = buf.getvalue()
    except Exception:
        pass
    files = {"images": ("plant.jpg", image_bytes, "image/jpeg")}

    try:
        response = requests.post(
            f"{PLANTNET_BASE_URL}/{endpoint}",
            params={"api-key": PLANTNET_API_KEY},
            files=files,
            timeout=(30, 180)
        )
    except requests.Timeout:
        return jsonify({
            "success": False,
            "error": "PlantNet request timed out. Please try again."
        }), 504
    except requests.RequestException:
        app.logger.exception("PlantNet connection failed")
        return jsonify({
            "success": False,
            "error": "Could not connect to PlantNet. Check the server internet connection and try again."
        }), 502

    try:
        result = response.json()
    except ValueError:
        app.logger.error("PlantNet returned a non-JSON response (HTTP %s)", response.status_code)
        return jsonify({
            "success": False,
            "error": "PlantNet returned an invalid response.",
            "plantnet_status": response.status_code
        }), 502

    if not response.ok:
        # Keep the useful provider error, but never return or log the API key.
        return jsonify({
            "success": False,
            "error": "PlantNet could not process the image.",
            "plantnet_status": response.status_code,
            "plantnet_error": result
        }), 502

    return jsonify({"success": True, "data": result}), 200


@app.route("/identify/plant", methods=["POST"])
def identify_plant():
    return identify_plant_image("identify/all")


@app.route("/identify/disease", methods=["POST"])
def identify_disease():
    return identify_plant_image("diseases/identify")


if __name__ == "__main__":
    # For local development. Use a production WSGI server (e.g. gunicorn) when deploying.
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", "5000")), debug=False)
