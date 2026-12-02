from __future__ import annotations

import atexit
import getpass
import html
import io
import os
import re
import secrets
import smtplib
import ssl
import sys
import threading
import uuid
from datetime import date, datetime, timedelta, timezone
from email.headerregistry import Address
from email.message import EmailMessage
from functools import lru_cache, wraps
from typing import Any, Callable

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F
from bson import ObjectId
from dotenv import load_dotenv
from flask import Flask, jsonify, redirect, request, send_file, send_from_directory, session, url_for
from gridfs import GridFSBucket
from gridfs.errors import NoFile
from PIL import Image, ImageOps, UnidentifiedImageError
from pymongo import ASCENDING, DESCENDING, MongoClient
from pymongo.errors import DuplicateKeyError, PyMongoError
from torchvision import models
from werkzeug.exceptions import RequestEntityTooLarge
from werkzeug.security import check_password_hash, generate_password_hash


BASE_DIR = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(BASE_DIR, ".env"))

MAX_IMAGE_SIZE_BYTES = 10 * 1024 * 1024
SCAN_IMAGE_DIR = os.path.join(BASE_DIR, "uploads")
ALLOWED_IMAGE_FORMATS = {
    "JPEG": "image/jpeg",
    "PNG": "image/png",
    "WEBP": "image/webp",
}
IMAGE_FILE_EXTENSIONS = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
}
WEIGHTS_PATH = os.path.join(BASE_DIR, "model", "DR_effinetB6_best.pth")
RETINAL_REFERENCE_DIR = os.path.join(BASE_DIR, "Images")
RETINAL_QUALITY_SIZE = 256
THRESHOLDS = [0.5422, 1.3408, 2.5937, 3.4878]
GRADE_INFO = [
    ("No DR", "Normal"),
    ("Mild NPDR", "Low Risk"),
    ("Moderate NPDR", "Medium Risk"),
    ("Severe NPDR", "High Risk"),
    ("Proliferative DR", "Critical"),
]
REJECTION_REASON_LABELS = {
    "image_quality": "Image quality is insufficient for a reliable assessment.",
    "not_retinal": "The image is not a gradable retinal fundus photograph.",
    "patient_mismatch": "Patient details or eye laterality could not be verified.",
    "incomplete_information": "Required patient information is missing.",
    "duplicate_submission": "This is a duplicate screening submission.",
    "other": "Other reason; see the doctor's notes.",
}
MANAGED_ACCOUNT_ROLES = {"patient", "clinic", "doctor"}
LOGIN_ROLES = MANAGED_ACCOUNT_ROLES | {"admin"}
ADMIN_PROFILE = {"name": "Admin User", "role": "Admin", "id": "AD-001"}

app = Flask(__name__)
app.config.update(
    SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
    MAX_CONTENT_LENGTH=2 * MAX_IMAGE_SIZE_BYTES + 1024 * 1024,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE", "false").lower() == "true",
    PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
)
device = torch.device("cuda" if torch.cuda.is_available() else "cpu")

mongo_client = MongoClient(
    os.environ.get("MONGODB_URI", "mongodb://127.0.0.1:27017"),
    serverSelectionTimeoutMS=5000,
)
atexit.register(mongo_client.close)
mongo_database = mongo_client[os.environ.get("MONGODB_DATABASE", "retinascan_ai")]
scan_records = mongo_database["scans"]
image_bucket = GridFSBucket(mongo_database)
patients = mongo_database["patients"]
doctors = mongo_database["doctors"]
clinics = mongo_database["clinics"]
activity_log = mongo_database["activity"]
users = mongo_database["users"]


def bootstrap_admin_account(username: str, password: str) -> None:
    username = username.strip().lower()
    if not username or not password:
        return
    users.update_one(
        {"username": username, "role": "admin"},
        {
            "$set": {
                "username": username,
                "passwordHash": generate_password_hash(password),
                "role": "admin",
                "name": ADMIN_PROFILE["name"],
                "recordId": ADMIN_PROFILE["id"],
                "active": True,
            },
            "$setOnInsert": {"createdAt": datetime.now(timezone.utc)},
        },
        upsert=True,
    )


try:
    mongo_client.admin.command("ping")
    scan_records.create_index([("createdAt", DESCENDING)])
    patients.create_index([("date", DESCENDING)])
    doctors.create_index([("status", 1)])
    activity_log.create_index([("createdAt", DESCENDING)])
    users.create_index(
        [("username", ASCENDING), ("role", ASCENDING)],
        unique=True,
    )
    bootstrap_admin_account(
        os.environ.get("BOOTSTRAP_ADMIN_USERNAME", ""),
        os.environ.get("BOOTSTRAP_ADMIN_PASSWORD", ""),
    )
except PyMongoError as exc:
    app.logger.exception("Could not initialize the local MongoDB database")
    raise RuntimeError("MongoDB is required; check MONGODB_URI and start the server") from exc


def build_model() -> nn.Module:
    model = models.efficientnet_b6(weights=None)
    in_features = model.classifier[1].in_features
    model.classifier = nn.Sequential(
        nn.Dropout(p=0.4, inplace=True),
        nn.Linear(in_features, 1),
    )
    model.load_state_dict(torch.load(WEIGHTS_PATH, map_location=device, weights_only=True))
    model.to(device)
    model.eval()
    return model


model = build_model() if os.path.exists(WEIGHTS_PATH) else None
_model_inference_lock = threading.Lock()


def require_roles(*allowed_roles: str) -> Callable:
    def decorator(view: Callable) -> Callable:
        @wraps(view)
        def wrapped(*args: Any, **kwargs: Any):
            user = session.get("user")
            if user is None:
                if request.path.endswith(".html"):
                    return redirect(url_for("index"))
                return jsonify({"error": "Authentication required"}), 401
            if user["role"].lower() not in allowed_roles and user["role"].lower() != "admin":
                if request.path.endswith(".html"):
                    return redirect(url_for("index"))
                return jsonify({"error": "You do not have permission to access this resource"}), 403
            return view(*args, **kwargs)

        return wrapped

    return decorator


def parse_patient_dob(value: Any, today: date | None = None) -> tuple[str, int]:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Date of birth is required")
    try:
        birth_date = date.fromisoformat(value)
    except ValueError:
        raise ValueError("Enter a valid date of birth") from None
    if birth_date.isoformat() != value:
        raise ValueError("Enter a valid date of birth")

    reference_date = today or datetime.now(timezone.utc).date()
    age = reference_date.year - birth_date.year
    if (reference_date.month, reference_date.day) < (birth_date.month, birth_date.day):
        age -= 1
    if not 1 <= age <= 120:
        raise ValueError("Age calculated from date of birth must be between 1 and 120")
    return birth_date.isoformat(), age


def parse_blood_sugar_value(value: Any) -> float | None:
    if value is None:
        return None
    match = re.fullmatch(
        r"\s*(\d+(?:\.\d+)?)\s*(?:mg\s*/\s*dl)?\s*",
        str(value),
        re.IGNORECASE,
    )
    if not match:
        return None
    level = float(match.group(1))
    return level if np.isfinite(level) else None


def normalize_blood_sugar(value: Any, required: bool = False) -> str:
    raw_value = str(value or "").strip()
    if not raw_value:
        if required:
            raise ValueError("Blood sugar level is required")
        return "Not provided"
    level = parse_blood_sugar_value(raw_value)
    if level is None:
        raise ValueError("Blood sugar must be a number in mg/dL")
    if not 0 <= level <= 1000:
        raise ValueError("Blood sugar must be between 0 and 1000 mg/dL")
    return f"{level:g} mg/dL"


def classify_blood_sugar(value: Any) -> dict[str, str]:
    level = parse_blood_sugar_value(value)
    if level is None or level < 0:
        return {"condition": "Not classified", "severity": "No numeric reading"}
    if level < 70:
        condition, severity = "Hypoglycemia", "Dangerously low"
    elif level < 100:
        condition, severity = "Normal fasting", "Normal"
    elif level < 126:
        condition, severity = "Prediabetes fasting", "Elevated"
    elif level < 200:
        condition, severity = "High", "Diabetes range / elevated"
    elif level < 300:
        condition, severity = "Very high", "High"
    else:
        condition, severity = "Extremely high", "Urgent attention"
    return {"condition": condition, "severity": severity}


def serialize_document(document: dict[str, Any] | None) -> dict[str, Any] | None:
    if document is None:
        return None
    result = {key: value for key, value in document.items() if key != "_id"}
    result["id"] = str(document["_id"])
    if "sugar" in document:
        result["sugarAssessment"] = classify_blood_sugar(document.get("sugar"))
    return result


def log_activity(user: dict[str, str], action: str, details: str) -> None:
    activity_log.insert_one({
        "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M"),
        "createdAt": datetime.now(timezone.utc),
        "user": user["name"],
        "role": user["role"],
        "action": action,
        "details": details,
    })


def ben_graham_preprocess(image: Image.Image, size: int = 600) -> torch.Tensor:
    image = ImageOps.fit(image.convert("RGB"), (size, size), method=Image.Resampling.LANCZOS)
    arr = np.asarray(image, dtype=np.float32) / 255.0

    try:
        from scipy.ndimage import gaussian_filter
        enhanced = 4.0 * arr - 4.0 * gaussian_filter(arr, sigma=30) + 128.0 / 255.0
        arr = np.clip(enhanced, 0.0, 1.0)
    except ImportError:
        pass

    mean = np.array([0.485, 0.456, 0.406], dtype=np.float32)
    std = np.array([0.229, 0.224, 0.225], dtype=np.float32)
    arr = (arr - mean) / std
    tensor = torch.from_numpy(arr).permute(2, 0, 1).unsqueeze(0)
    return tensor.float().to(device)


def grade_prediction(raw_prediction: float) -> int:
    for grade, threshold in enumerate(THRESHOLDS):
        if raw_prediction < threshold:
            return grade
    return 4


def demo_confidence_score(raw_prediction: float) -> int:
    if not np.isfinite(raw_prediction):
        return 50

    grade = grade_prediction(raw_prediction)
    if grade == 0:
        boundary = THRESHOLDS[0]
        interval_width = THRESHOLDS[1] - boundary
        margin = boundary - raw_prediction
    elif grade == len(THRESHOLDS):
        boundary = THRESHOLDS[-1]
        interval_width = boundary - THRESHOLDS[-2]
        margin = raw_prediction - boundary
    else:
        lower = THRESHOLDS[grade - 1]
        upper = THRESHOLDS[grade]
        interval_width = upper - lower
        margin = min(raw_prediction - lower, upper - raw_prediction)

    normalized_margin = min(max(margin / (interval_width / 2), 0.0), 1.0)
    return int(round(50 + 50 * normalized_margin))


def backfill_demo_confidence(patient_documents: list[dict[str, Any]]) -> None:
    patients_by_scan_id = {}
    for patient in patient_documents:
        if patient.get("confidence") not in (None, 0):
            continue
        scan_id = patient.get("scanId")
        if isinstance(scan_id, str) and ObjectId.is_valid(scan_id):
            patients_by_scan_id[ObjectId(scan_id)] = patient
    if not patients_by_scan_id:
        return

    scans = scan_records.find({"_id": {"$in": list(patients_by_scan_id)}})
    for scan in scans:
        patient = patients_by_scan_id[scan["_id"]]
        patient_grade = patient.get("aiGrade")
        if type(patient_grade) is not int:
            continue
        raw_predictions = []
        for image_record in scan.get("images", {}).values():
            prediction = image_record.get("prediction", {})
            raw_prediction = prediction.get("rawPrediction")
            if (
                isinstance(raw_prediction, (int, float))
                and grade_prediction(float(raw_prediction)) == patient_grade
            ):
                raw_predictions.append(float(raw_prediction))
        if not raw_predictions:
            continue

        confidence = max(demo_confidence_score(raw) for raw in raw_predictions)
        patients.update_one(
            {"_id": patient["_id"]},
            {"$set": {"confidence": confidence}},
        )
        patient["confidence"] = confidence


def validate_image(image_bytes: bytes) -> str:
    try:
        with Image.open(io.BytesIO(image_bytes)) as image:
            image_format = image.format
            image.verify()
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise ValueError("Uploaded file is not a valid image") from exc

    content_type = ALLOWED_IMAGE_FORMATS.get(image_format)
    if content_type is None:
        raise ValueError("Only JPEG, PNG, and WebP images are supported")
    return content_type


def retinal_image_features(image: Image.Image) -> dict[str, float]:
    sample = ImageOps.fit(
        image.convert("RGB"),
        (RETINAL_QUALITY_SIZE, RETINAL_QUALITY_SIZE),
        method=Image.Resampling.BILINEAR,
    )
    rgb = np.asarray(sample, dtype=np.float32)
    gray = rgb.mean(axis=2)
    foreground = gray > 12
    ys, xs = np.where(foreground)
    if not len(xs):
        raise ValueError("No retinal image area was detected")

    border = np.concatenate((
        gray[:8].ravel(),
        gray[-8:].ravel(),
        gray[:, :8].ravel(),
        gray[:, -8:].ravel(),
    ))
    laplacian = (
        -4 * gray[1:-1, 1:-1]
        + gray[:-2, 1:-1]
        + gray[2:, 1:-1]
        + gray[1:-1, :-2]
        + gray[1:-1, 2:]
    )
    channel_means = rgb[foreground].mean(axis=0)
    return {
        "foreground_fraction": float(foreground.mean()),
        "field_aspect": float(
            (xs.max() - xs.min() + 1) / (ys.max() - ys.min() + 1)
        ),
        "dark_border_fraction": float((border < 12).mean()),
        "red_green_ratio": float(channel_means[0] / max(channel_means[1], 1)),
        "texture_std": float(gray[foreground].std()),
        "sharpness": float(laplacian.var()),
    }


@lru_cache(maxsize=4)
def _cached_retinal_reference_features(
    reference_directory: str,
    reference_signature: tuple[tuple[str, int, int], ...],
) -> tuple[dict[str, float], ...]:
    references = []
    for filename, _, _ in reference_signature:
        try:
            with Image.open(os.path.join(reference_directory, filename)) as image:
                references.append(retinal_image_features(image))
        except (UnidentifiedImageError, OSError, ValueError):
            app.logger.warning("Skipping unreadable retinal reference image %s", filename)
    return tuple(references)


def retinal_reference_features() -> tuple[dict[str, float], ...]:
    reference_directory = os.path.abspath(RETINAL_REFERENCE_DIR)
    try:
        filenames = sorted(os.listdir(reference_directory))
    except OSError:
        app.logger.exception("Could not read the Images retinal reference folder")
        return ()

    reference_signature = []
    for filename in filenames:
        if os.path.splitext(filename)[1].lower() not in {".jpg", ".jpeg", ".png", ".webp"}:
            continue
        try:
            stat = os.stat(os.path.join(reference_directory, filename))
        except OSError:
            app.logger.warning("Skipping inaccessible retinal reference image %s", filename)
            continue
        reference_signature.append((filename, stat.st_size, stat.st_mtime_ns))
    return _cached_retinal_reference_features(
        reference_directory,
        tuple(reference_signature),
    )


def validate_retinal_image(image_bytes: bytes) -> dict[str, Any]:
    try:
        with Image.open(io.BytesIO(image_bytes)) as image:
            if min(image.size) < RETINAL_QUALITY_SIZE:
                return {
                    "valid": False,
                    "reason": "Image resolution is too low; upload a larger retinal image.",
                }
            features = retinal_image_features(image)
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        return {"valid": False, "reason": f"Could not analyze image: {exc}"}

    references = retinal_reference_features()
    if not references:
        return {
            "valid": False,
            "reason": "No reference images found in the Images folder.",
        }

    def reference_percentile(feature: str, percentile: float) -> float:
        return float(np.percentile(
            [reference[feature] for reference in references],
            percentile,
        ))

    fundus_like = (
        reference_percentile("foreground_fraction", 5) - 0.20
        <= features["foreground_fraction"]
        <= reference_percentile("foreground_fraction", 95) + 0.20
        and reference_percentile("field_aspect", 5) - 0.25
        <= features["field_aspect"]
        <= reference_percentile("field_aspect", 95) + 0.25
        and features["dark_border_fraction"]
        >= max(0.05, reference_percentile("dark_border_fraction", 1) - 0.10)
        and features["red_green_ratio"]
        >= max(1.05, reference_percentile("red_green_ratio", 10) * 0.5)
        and features["texture_std"]
        >= max(10, reference_percentile("texture_std", 10) * 0.5)
    )
    if not fundus_like:
        return {
            "valid": False,
            "reason": "Image does not resemble a retinal fundus photo in the Images folder.",
        }

    sharpness_threshold = reference_percentile("sharpness", 10) * 0.75
    if features["sharpness"] < sharpness_threshold:
        return {
            "valid": False,
            "reason": "Image appears blurred; upload a clearer retinal image.",
            "sharpness": round(features["sharpness"], 1),
        }
    return {
        "valid": True,
        "reason": "Image looks like a clear retinal fundus photo.",
        "sharpness": round(features["sharpness"], 1),
    }


def predict_image(image_bytes: bytes) -> dict[str, Any]:
    if model is None:
        raise RuntimeError("Model weights are not available")

    image = Image.open(io.BytesIO(image_bytes)).convert("RGB")
    tensor = ben_graham_preprocess(image)
    with _model_inference_lock:
        with torch.no_grad():
            raw_prediction = float(model(tensor).item())

    grade = grade_prediction(raw_prediction)
    label, severity = GRADE_INFO[grade]
    return {
        "grade": grade,
        "label": label,
        "severity": severity,
        "confidence": demo_confidence_score(raw_prediction),
        "rawPrediction": round(raw_prediction, 4),
        "model": "EfficientNet-B6",
    }


def generate_gradcam_heatmap(image_bytes: bytes) -> bytes:
    if model is None:
        raise RuntimeError("Model weights are not available")

    try:
        with Image.open(io.BytesIO(image_bytes)) as uploaded_image:
            image = uploaded_image.convert("RGB")
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise ValueError("Could not read the uploaded retinal image") from exc

    tensor = ben_graham_preprocess(image)
    activations: dict[str, torch.Tensor] = {}

    def capture_feature_map(*hook_args: Any) -> None:
        feature_map = hook_args[-1]
        if not isinstance(feature_map, torch.Tensor):
            raise RuntimeError("The model feature layer did not return a tensor")
        activations["feature_map"] = feature_map

    with _model_inference_lock:
        feature_layer = model.features[-1]
        hook = feature_layer.register_forward_hook(capture_feature_map)
        try:
            with torch.enable_grad():
                prediction = model(tensor)
                feature_map = activations.get("feature_map")
                if feature_map is None:
                    raise RuntimeError("The model did not produce a feature map")
                gradients, = torch.autograd.grad(
                    prediction.reshape(-1).sum(),
                    feature_map,
                )
                channel_weights = gradients.mean(dim=(2, 3), keepdim=True)
                cam = F.relu((channel_weights * feature_map).sum(dim=1, keepdim=True))
                cam = F.interpolate(
                    cam,
                    size=(600, 600),
                    mode="bilinear",
                    align_corners=False,
                )[0, 0]
                minimum = cam.min()
                value_range = (cam.max() - minimum).item()
                if not np.isfinite(value_range) or value_range <= 1e-8:
                    raise ValueError("The model could not produce a useful heatmap for this image")
                cam = ((cam - minimum) / value_range).detach().cpu().numpy()
        finally:
            hook.remove()

    heatmap_image = Image.fromarray(np.uint8(np.clip(cam, 0, 1) * 255))
    colored_heatmap = ImageOps.colorize(
        heatmap_image,
        black="#102a56",
        mid="#ffe44d",
        white="#e43d30",
    )
    alpha_mask = heatmap_image.point(lambda value: int(value * 0.5))
    original_image = ImageOps.fit(
        image,
        (600, 600),
        method=Image.Resampling.LANCZOS,
    )
    overlay = Image.composite(colored_heatmap, original_image, alpha_mask)
    output = io.BytesIO()
    overlay.save(output, format="JPEG", quality=90)
    return output.getvalue()


def patient_eye_status(grade: int) -> str:
    return ("Clear", "Mild DR", "DR Detected", "Severe DR", "Severe DR")[grade]


def remove_local_scan_files(file_paths: list[str]) -> None:
    for file_path in file_paths:
        try:
            os.remove(file_path)
        except FileNotFoundError:
            continue
        except OSError:
            app.logger.exception("Could not remove incomplete local scan image %s", file_path)


@app.errorhandler(RequestEntityTooLarge)
def request_too_large(_error):
    app.logger.warning("Rejected oversized upload request: %s", _error)
    return jsonify({"error": "Request body is too large; each image must be 10 MB or smaller"}), 413


@app.errorhandler(PyMongoError)
def database_error(error):
    app.logger.error("MongoDB request failed: %s", error, exc_info=True)
    return jsonify({"error": "Database request failed; please try again"}), 503


@app.route("/")
def index():
    return send_from_directory(BASE_DIR, "index.html")


@app.route("/index.html")
def login_page():
    return redirect(url_for("index"))


@app.route("/patient.html")
@require_roles("patient")
def patient_page():
    return send_from_directory(BASE_DIR, "patient.html")


@app.route("/clinic.html")
@require_roles("clinic")
def clinic_page():
    return send_from_directory(BASE_DIR, "clinic.html")


@app.route("/doctor.html")
@require_roles("doctor")
def doctor_page():
    return send_from_directory(BASE_DIR, "doctor.html")


@app.route("/admin.html")
@require_roles("admin")
def admin_page():
    return send_from_directory(BASE_DIR, "admin.html")


@app.route("/style.css")
def stylesheet():
    return send_from_directory(BASE_DIR, "style.css")


@app.route("/<filename>.js")
def javascript_file(filename: str):
    allowed_files = {"app", "login", "patient", "clinic", "doctor", "admin"}
    if filename not in allowed_files:
        return jsonify({"error": "File not found"}), 404
    return send_from_directory(BASE_DIR, f"{filename}.js")


@app.route("/assets/<path:filename>")
def asset(filename: str):
    return send_from_directory(os.path.join(BASE_DIR, "assets"), filename)


@app.route("/api/login", methods=["POST"])
def login():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        data = {}
    role = str(data.get("role", "")).lower()
    username = str(data.get("username", "")).strip().lower()
    password = str(data.get("password", ""))

    if role not in LOGIN_ROLES or not username or not password:
        return jsonify({"error": "Invalid username, password, or role"}), 401

    account = users.find_one({
        "username": username,
        "role": role,
        "active": {"$ne": False},
    })
    if not account or not all(
        isinstance(account.get(field), str)
        for field in ("name", "role", "recordId", "passwordHash")
    ):
        return jsonify({"error": "Invalid username, password, or role"}), 401
    password_hash = account["passwordHash"]
    try:
        valid_password = (
            isinstance(password_hash, str)
            and check_password_hash(password_hash, password)
        )
    except (TypeError, ValueError):
        app.logger.warning("An account has an invalid stored password hash")
        valid_password = False
    if not valid_password:
        return jsonify({"error": "Invalid username, password, or role"}), 401

    user = {
        "name": account["name"],
        "role": account["role"].capitalize(),
        "id": str(account["recordId"]),
    }
    session.clear()
    session["user"] = user
    session.permanent = True
    try:
        log_activity(user, "Login", f"Signed in as {user['role']}")
    except PyMongoError:
        app.logger.exception("Could not record login activity")
    return jsonify({"user": user})


def create_user_account(
    username: str,
    password: str,
    role: str,
    name: str,
    record_id: str,
) -> None:
    username = username.strip().lower()
    role = role.strip().lower()
    if not username or not password or not name.strip() or not record_id.strip():
        raise ValueError("Username, password, role, name, and record ID are required")
    if role not in MANAGED_ACCOUNT_ROLES:
        raise ValueError(f"Role must be one of: {', '.join(sorted(MANAGED_ACCOUNT_ROLES))}")

    users.insert_one({
        "username": username,
        "passwordHash": generate_password_hash(password),
        "role": role,
        "name": name.strip(),
        "recordId": record_id.strip(),
        "active": True,
        "createdAt": datetime.now(timezone.utc),
    })


def create_user_interactively() -> None:
    username = input("Username: ")
    role = input("Role (patient, clinic, doctor): ")
    name = input("Display name: ")
    record_id = input("Linked profile ID (for example PT-XXXXXXXX or DR-XXXXXXXX): ")
    password = getpass.getpass("Password: ")
    confirmation = getpass.getpass("Confirm password: ")
    if password != confirmation:
        raise ValueError("Passwords do not match")
    create_user_account(username, password, role, name, record_id)
    print("Account created.")


def build_managed_profile(data: dict[str, Any], role: str, record_id: str) -> dict[str, Any]:
    name = str(data.get("name", "")).strip()
    now = datetime.now(timezone.utc)
    if role == "patient":
        dob, age = parse_patient_dob(data.get("dob"), today=now.date())
        gender = str(data.get("gender", "")).strip()
        if gender not in {"Male", "Female", "Other"}:
            raise ValueError("Select a valid patient gender")
        return {
            "_id": record_id,
            "name": name,
            "dob": dob,
            "age": age,
            "gender": gender,
            "phone": str(data.get("phone", "")).strip(),
            "email": str(data.get("email", "")).strip(),
            "sugar": normalize_blood_sugar(data.get("sugar")),
            "history": str(data.get("history", "")).strip(),
            "notes": "",
            "date": now.date().isoformat(),
            "leftStatus": "Not screened",
            "rightStatus": "Not screened",
            "aiGrade": None,
            "doctorStatus": "Not screened",
            "doctor": "-",
            "priority": 4,
            "treatment": "",
            "description": "",
            "confidence": 0,
            "findings": [],
            "createdAt": now,
        }
    if role == "clinic":
        return {
            "_id": record_id,
            "name": name,
            "active": True,
            "totalScans": 0,
            "createdAt": now,
        }
    specialty = str(data.get("specialty", "")).strip()
    if not specialty:
        raise ValueError("Doctor specialty is required")
    initials = "".join(part[0] for part in name.split()[:2]).upper()
    return {
        "_id": record_id,
        "name": name,
        "spec": specialty,
        "status": "offline",
        "casesToday": 0,
        "currentCase": None,
        "avatar": initials,
        "createdAt": now,
    }


def remove_managed_profile(collection: Any, record_id: str) -> None:
    try:
        collection.delete_one({"_id": record_id})
    except PyMongoError:
        app.logger.exception("Could not roll back an incomplete user profile")


@app.route("/api/session")
def current_session():
    user = session.get("user")
    if user is None:
        return jsonify({"error": "Authentication required"}), 401
    return jsonify({"user": user})


@app.route("/api/logout", methods=["POST"])
def logout():
    session.clear()
    return jsonify({"status": "ok"})


@app.route("/api/admin/users", methods=["GET", "POST"])
@require_roles("admin")
def manage_users():
    if request.method == "GET":
        try:
            account_list = [
                {
                    "username": account["username"],
                    "name": account["name"],
                    "role": account["role"],
                    "recordId": account["recordId"],
                    "active": account.get("active", True),
                    "createdAt": account.get("createdAt"),
                }
                for account in users.find(
                    {"role": {"$in": sorted(MANAGED_ACCOUNT_ROLES)}},
                    {"passwordHash": 0},
                ).sort("createdAt", DESCENDING)
            ]
        except PyMongoError:
            app.logger.exception("Could not list user accounts")
            return jsonify({"error": "Could not load user accounts"}), 503
        return jsonify({"users": account_list})

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "User details are required"}), 400
    username = str(data.get("username", "")).strip().lower()
    password = data.get("password")
    role = str(data.get("role", "")).strip().lower()
    name = str(data.get("name", "")).strip()
    if role not in MANAGED_ACCOUNT_ROLES:
        return jsonify({"error": "Choose a patient, clinic, or doctor role"}), 400
    if not username or len(username) > 128 or not name or len(name) > 120:
        return jsonify({"error": "Username and display name are required"}), 400
    if not isinstance(password, str) or len(password) < 8 or len(password) > 128:
        return jsonify({"error": "Password must be between 8 and 128 characters"}), 400

    if role == "patient":
        contact_fields = ("phone", "email", "sugar", "history")
        if any(len(str(data.get(field, ""))) > 256 for field in contact_fields):
            return jsonify({"error": "Patient details are too long"}), 400
    if role == "doctor" and len(str(data.get("specialty", ""))) > 100:
        return jsonify({"error": "Doctor specialty is too long"}), 400

    try:
        if users.find_one({"username": username}):
            return jsonify({"error": "That username is already in use"}), 409
        record_prefix = {"patient": "PT", "clinic": "CL", "doctor": "DR"}[role]
        record_id = f"{record_prefix}-{uuid.uuid4().hex[:8].upper()}"
        profile = build_managed_profile(data, role, record_id)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    profile_collection = {
        "patient": patients,
        "clinic": clinics,
        "doctor": doctors,
    }[role]
    profile_created = False
    try:
        profile_collection.insert_one(profile)
        profile_created = True
        create_user_account(username, password, role, name, record_id)
    except DuplicateKeyError:
        if profile_created:
            remove_managed_profile(profile_collection, record_id)
        return jsonify({"error": "That username or profile ID is already in use"}), 409
    except PyMongoError:
        if profile_created:
            remove_managed_profile(profile_collection, record_id)
        app.logger.exception("Could not create user account")
        return jsonify({"error": "Could not create user account"}), 503

    created_user = {
        "username": username,
        "name": name,
        "role": role,
        "recordId": record_id,
        "active": True,
    }
    try:
        log_activity(
            session["user"],
            "Create user",
            f"Created {role} account {username} ({record_id})",
        )
    except PyMongoError:
        app.logger.exception("Could not record user creation activity")
    return jsonify({"user": created_user}), 201


@app.route("/api/health")
def health():
    try:
        mongo_client.admin.command("ping")
    except PyMongoError:
        app.logger.exception("MongoDB health check failed")
        return jsonify({
            "status": "error",
            "modelLoaded": model is not None,
            "device": str(device),
            "databaseConnected": False,
        }), 503

    return jsonify({
        "status": "ok",
        "modelLoaded": model is not None,
        "device": str(device),
        "databaseConnected": True,
    })


@app.route("/api/validate-image", methods=["POST"])
@require_roles("clinic")
def validate_uploaded_retinal_image():
    file_storage = request.files.get("image")
    if file_storage is None:
        return jsonify({"error": "Select an image to check"}), 400
    image_bytes = file_storage.read(MAX_IMAGE_SIZE_BYTES + 1)
    if not image_bytes:
        return jsonify({"error": "The selected image is empty"}), 400
    if len(image_bytes) > MAX_IMAGE_SIZE_BYTES:
        return jsonify({"error": "Image must be 10 MB or smaller"}), 413
    try:
        validate_image(image_bytes)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 422
    return jsonify(validate_retinal_image(image_bytes))


@app.route("/api/patients")
@require_roles("patient", "clinic", "doctor")
def list_patients():
    user = session["user"]
    query: dict[str, Any] = {}
    if user["role"].lower() == "patient":
        query["_id"] = user["id"]
    search = request.args.get("q", "").strip()
    status = request.args.get("status", "").strip()
    if search:
        escaped = re.escape(search)
        query["$or"] = [
            {"name": {"$regex": escaped, "$options": "i"}},
            {"_id": {"$regex": escaped, "$options": "i"}},
        ]
    if status in {"Pending", "Reviewed", "Rejected"}:
        query["doctorStatus"] = status
    documents = list(patients.find(query).sort("date", DESCENDING))
    backfill_demo_confidence(documents)
    return jsonify({"patients": [serialize_document(document) for document in documents]})


@app.route("/api/patients/<patient_id>")
@require_roles("patient", "clinic", "doctor")
def get_patient(patient_id: str):
    user = session["user"]
    if user["role"].lower() == "patient" and user["id"] != patient_id:
        return jsonify({"error": "Patient record not found"}), 404
    patient = patients.find_one({"_id": patient_id})
    if patient is None:
        return jsonify({"error": "Patient record not found"}), 404
    return jsonify({"patient": serialize_document(patient)})


@app.route("/api/doctors")
@require_roles("clinic")
def list_doctors():
    return jsonify({
        "doctors": [
            serialize_document(document)
            for document in doctors.find().sort("name", 1)
        ],
    })


@app.route("/api/doctors/me")
@require_roles("doctor")
def get_doctor_profile():
    user = session["user"]
    doctor = (
        doctors.find_one(sort=[("_id", ASCENDING)])
        if user["role"].lower() == "admin"
        else doctors.find_one({"_id": user["id"]})
    )
    if doctor is None:
        return jsonify({"error": "Doctor profile not found"}), 404
    return jsonify({"doctor": serialize_document(doctor)})


@app.route("/api/clinics")
@require_roles("admin")
def list_clinics():
    return jsonify({
        "clinics": [
            serialize_document(document)
            for document in clinics.find().sort("name", 1)
        ],
    })


@app.route("/api/doctors/me/status", methods=["PATCH"])
@require_roles("doctor")
def update_doctor_status():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        data = {}
    status = data.get("status")
    if status not in {"online", "offline"}:
        return jsonify({"error": "Status must be online or offline"}), 400
    user = session["user"]
    if user["role"].lower() == "admin":
        doctor = doctors.find_one(sort=[("_id", ASCENDING)])
        if doctor is None:
            return jsonify({"error": "Doctor profile not found"}), 404
        doctor_id = doctor["_id"]
    else:
        doctor_id = user["id"]
    result = doctors.update_one({"_id": doctor_id}, {"$set": {"status": status}})
    if result.matched_count == 0:
        return jsonify({"error": "Doctor profile not found"}), 404
    return jsonify({"status": status})


@app.route("/api/dashboard")
@require_roles("clinic", "doctor", "admin")
def dashboard():
    user = session["user"]
    all_patients = list(patients.find())
    all_doctors = list(doctors.find())
    all_clinics = list(clinics.find())
    pending = [patient for patient in all_patients if patient.get("doctorStatus") == "Pending"]
    reviewed = [patient for patient in all_patients if patient.get("doctorStatus") == "Reviewed"]
    today = datetime.now(timezone.utc).date().isoformat()
    today_count = sum(patient.get("date") == today for patient in all_patients)

    daily_counts = {day: 0 for day in ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")}
    monthly_counts: dict[str, int] = {}
    grade_counts = [0, 0, 0, 0, 0]
    for patient in all_patients:
        try:
            patient_date = datetime.strptime(patient["date"], "%Y-%m-%d")
        except (KeyError, TypeError, ValueError):
            continue
        daily_counts[patient_date.strftime("%a")] += 1
        month = patient_date.strftime("%Y-%m")
        monthly_counts[month] = monthly_counts.get(month, 0) + 1
        grade = patient.get("aiGrade")
        if isinstance(grade, int) and 0 <= grade < len(grade_counts):
            grade_counts[grade] += 1

    activity = [
        serialize_document(record)
        for record in activity_log.find().sort("createdAt", DESCENDING).limit(10)
    ]
    return jsonify({
        "totalPatients": len(all_patients),
        "activeClinics": sum(bool(clinic.get("active")) for clinic in all_clinics),
        "onlineDoctors": sum(doctor.get("status") == "online" for doctor in all_doctors),
        "casesToday": today_count,
        "pendingReviews": len(pending),
        "urgentCases": sum(patient.get("priority", 4) <= 2 for patient in pending),
        "reviewedCases": len(reviewed),
        "approvalRate": round(len(reviewed) / len(all_patients) * 100, 1) if all_patients else 0,
        "gradeCounts": grade_counts,
        "dailyScreenings": [{"label": label, "value": value} for label, value in daily_counts.items()],
        "monthlyScreenings": [
            {"label": datetime.strptime(month, "%Y-%m").strftime("%b"), "value": value}
            for month, value in sorted(monthly_counts.items())
        ],
        "activity": activity,
        "userRole": user["role"],
    })


def send_patient_report_email(patient: dict[str, Any]) -> tuple[bool, str]:
    recipient = str(patient.get("email", "")).strip()
    if not recipient:
        return False, "Patient has no email address on file; report email was not sent."
    try:
        recipient_address = Address(addr_spec=recipient)
    except ValueError:
        return False, "Patient email address is invalid; report email was not sent."

    mail_server = os.environ.get("MAIL_SERVER", "").strip()
    mail_port = os.environ.get("MAIL_PORT", "").strip()
    sender = os.environ.get("MAIL_DEFAULT_SENDER", "").strip()
    username = os.environ.get("MAIL_USERNAME", "").strip()
    password = os.environ.get("MAIL_PASSWORD", "")
    if not mail_server or not mail_port or not sender:
        return False, "Mail settings are incomplete; report email was not sent."
    if bool(username) != bool(password):
        return False, "Mail credentials are incomplete; report email was not sent."
    try:
        port = int(mail_port)
    except ValueError:
        return False, "MAIL_PORT must be a valid port number; report email was not sent."

    grade = patient.get("aiGrade")
    if type(grade) is int and grade in range(len(GRADE_INFO)):
        grade_label, risk_level = GRADE_INFO[grade]
        assessment = f"Grade {grade} - {grade_label} ({risk_level})"
    else:
        assessment = "Not available"

    def format_value(value: Any) -> str:
        if value is None:
            return "Not provided"
        if isinstance(value, datetime):
            if value.tzinfo is None:
                return value.isoformat(sep=" ", timespec="minutes")
            return value.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        if isinstance(value, (list, tuple)):
            return "\n".join(str(item) for item in value) or "Not provided"
        text = str(value).strip()
        return text or "Not provided"

    confidence = patient.get("confidence")
    confidence_text = (
        f"{format_value(confidence)}% (demo threshold-margin estimate; not calibrated)"
        if isinstance(confidence, (int, float)) and confidence > 0
        else "Not available"
    )
    review_rows = [
        ("Screening date", patient.get("date")),
        ("Left eye status", patient.get("leftStatus")),
        ("Right eye status", patient.get("rightStatus")),
        ("Assessment", assessment),
        ("Demo confidence estimate", confidence_text),
        ("Review status", patient.get("doctorStatus", "Reviewed")),
        ("Reviewed by", patient.get("doctor")),
        ("Reviewed on", patient.get("reviewedAt")),
    ]
    if patient.get("rejectionReason"):
        review_rows.append(("Reason for rejection", patient["rejectionReason"]))
    review_rows.extend(
        [
            ("Findings", patient.get("findings")),
            ("Doctor's notes", patient.get("description")),
            ("Treatment or follow-up", patient.get("treatment")),
        ]
    )
    sections = [
        (
            "Patient details",
            [
                ("Patient ID", patient.get("_id")),
                ("Full name", patient.get("name")),
                ("Date of birth", patient.get("dob")),
                ("Age", patient.get("age")),
                ("Gender", patient.get("gender")),
                ("Phone", patient.get("phone")),
                ("Email", patient.get("email")),
                ("Blood sugar", patient.get("sugar")),
                ("Medical history", patient.get("history")),
                ("Patient notes", patient.get("notes")),
            ],
        ),
        (
            "Screening and doctor review",
            review_rows,
        ),
    ]

    plain_lines = [
        f"Hello {format_value(patient.get('name'))},",
        "",
        "Your retinal screening case has been reviewed. The report details are below.",
        "",
    ]
    html_rows = []
    for section_title, rows in sections:
        plain_lines.extend((section_title, "-" * len(section_title)))
        html_rows.append(
            '<tr><td colspan="2" style="padding:18px 16px 8px;'
            'font-size:16px;font-weight:700;color:#173b63;">'
            f"{html.escape(section_title)}</td></tr>"
        )
        for label, raw_value in rows:
            value = format_value(raw_value)
            plain_lines.append(f"{label}: {value}")
            html_value = html.escape(value).replace("\r\n", "\n").replace("\r", "\n").replace("\n", "<br>")
            html_rows.append(
                '<tr>'
                '<td style="width:34%;padding:10px 16px;border-top:1px solid #e6edf5;'
                'font-size:14px;font-weight:600;color:#52657a;vertical-align:top;">'
                f"{html.escape(label)}</td>"
                '<td style="padding:10px 16px;border-top:1px solid #e6edf5;'
                'font-size:14px;color:#172b4d;vertical-align:top;">'
                f"{html_value}</td>"
                '</tr>'
            )
        plain_lines.append("")
    plain_lines.extend(
        [
            "Eye photos are not attached to this email.",
            "Please contact your doctor if you have questions about this report.",
        ]
    )
    patient_name = html.escape(format_value(patient.get("name")))
    html_content = (
        '<!doctype html><html><body style="margin:0;padding:24px;background:#f2f5f9;'
        'font-family:Arial,Helvetica,sans-serif;color:#172b4d;">'
        '<table role="presentation" width="100%" cellspacing="0" cellpadding="0" '
        'style="max-width:720px;margin:0 auto;background:#ffffff;border:1px solid #e1e8f0;'
        'border-radius:12px;overflow:hidden;">'
        '<tr><td style="padding:26px 28px;background:#173b63;color:#ffffff;">'
        '<div style="font-size:12px;letter-spacing:1px;text-transform:uppercase;'
        'color:#c7ddf4;">RetinaScan AI</div>'
        '<h1 style="margin:10px 0 0;font-size:24px;line-height:1.3;">'
        'Your retinal screening report</h1></td></tr>'
        '<tr><td style="padding:24px 28px 8px;font-size:15px;line-height:1.6;">'
        f"Hello {patient_name},<br>Your case has been reviewed. The report details are below."
        '</td></tr>'
        f'{"".join(html_rows)}'
        '<tr><td style="padding:20px 28px 24px;font-size:12px;line-height:1.6;'
        'color:#63758a;">Eye photos are not attached to this email. Please contact your doctor '
        'if you have questions about this report.</td></tr></table></body></html>'
    )

    message = EmailMessage()
    message["Subject"] = "Your retinal screening report is ready"
    message["From"] = sender
    message["To"] = recipient_address
    message.set_content("\n".join(plain_lines))
    message.add_alternative(html_content, subtype="html")

    use_tls = os.environ.get("MAIL_USE_TLS", "true").strip().lower() == "true"
    with smtplib.SMTP(mail_server, port, timeout=15) as smtp:
        smtp.ehlo()
        if use_tls:
            smtp.starttls(context=ssl.create_default_context())
            smtp.ehlo()
        if username:
            smtp.login(username, password)
        smtp.send_message(message)
    return True, "Report email sent."


@app.route("/api/patients/<patient_id>/review", methods=["POST"])
@require_roles("doctor")
def submit_review(patient_id: str):
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        data = {}
    notes = str(data.get("description", "")).strip()
    treatment = str(data.get("treatment", "")).strip()
    action = data.get("action", "approve")
    if not notes:
        return jsonify({"error": "Doctor notes are required"}), 400
    if action not in {"approve", "reject"}:
        return jsonify({"error": "Action must be approve or reject"}), 400
    rejection_reason = data.get("rejectionReason")
    if action == "reject" and (
        not isinstance(rejection_reason, str)
        or rejection_reason not in REJECTION_REASON_LABELS
    ):
        return jsonify({"error": "Choose a valid reason for rejecting this case"}), 400

    update: dict[str, Any] = {
        "doctorStatus": "Reviewed" if action == "approve" else "Rejected",
        "doctor": session["user"]["name"],
        "description": notes,
        "treatment": treatment,
        "reviewedAt": datetime.now(timezone.utc),
    }
    if action == "reject":
        update["rejectionReason"] = REJECTION_REASON_LABELS[rejection_reason]
    override = data.get("grade")
    if override is not None:
        try:
            grade = int(override)
        except (TypeError, ValueError):
            return jsonify({"error": "Grade must be an integer from 0 to 4"}), 400
        if grade not in range(5):
            return jsonify({"error": "Grade must be an integer from 0 to 4"}), 400
        update["aiGrade"] = grade

    result = patients.update_one(
        {"_id": patient_id, "doctorStatus": "Pending"},
        {"$set": update},
    )
    if result.matched_count == 0:
        return jsonify({"error": "Pending patient record not found"}), 404
    patient = patients.find_one({"_id": patient_id})
    try:
        log_activity(
            session["user"],
            "Approve" if action == "approve" else "Reject",
            f"{'Approved' if action == 'approve' else 'Rejected'} case {patient_id} ({patient['name']})",
        )
    except PyMongoError:
        app.logger.exception("Could not record doctor review activity")
    try:
        email_sent, email_message = send_patient_report_email(patient)
    except smtplib.SMTPAuthenticationError as exc:
        app.logger.error(
            "SMTP rejected report email credentials for patient %s (code %s)",
            patient_id,
            exc.smtp_code,
        )
        email_sent = False
        email_message = (
            "Review saved, but the mail server rejected its credentials. "
            "Check MAIL_USERNAME and MAIL_PASSWORD."
        )
    except (OSError, smtplib.SMTPException, ValueError):
        app.logger.exception("Could not send reviewed report email for patient %s", patient_id)
        email_sent = False
        email_message = "Review saved, but the report email could not be sent."
    return jsonify({
        "patient": serialize_document(patient),
        "notification": {"emailSent": email_sent, "message": email_message},
    })


@app.route("/api/predict", methods=["POST"])
@require_roles("clinic")
def predict():
    left = request.files.get("left")
    right = request.files.get("right")
    if not left and not right:
        return jsonify({"error": "Upload at least one retinal image"}), 400
    if model is None:
        return jsonify({"error": "Model weights could not be loaded"}), 503

    clinic_id = session["user"]["id"]
    if clinics.find_one({"_id": clinic_id}) is None:
        return jsonify({"error": "Clinic profile not found"}), 403

    form = request.form
    patient_name = form.get("patientName", "").strip()
    if not patient_name:
        return jsonify({"error": "Patient name is required"}), 400
    try:
        dob, age = parse_patient_dob(form.get("dob"))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    if form.get("gender", "").strip() not in {"Male", "Female", "Other"}:
        return jsonify({"error": "Select a valid gender"}), 400
    if not form.get("phone", "").strip():
        return jsonify({"error": "Phone number is required"}), 400
    try:
        sugar = normalize_blood_sugar(form.get("sugar"), required=True)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    uploads: dict[str, dict[str, Any]] = {}
    try:
        for eye, file_storage in (("left", left), ("right", right)):
            if file_storage is None:
                continue
            image_bytes = file_storage.read(MAX_IMAGE_SIZE_BYTES + 1)
            if not image_bytes:
                continue
            if len(image_bytes) > MAX_IMAGE_SIZE_BYTES:
                return jsonify({"error": "Each image must be 10 MB or smaller"}), 413
            content_type = validate_image(image_bytes)
            uploads[eye] = {
                "bytes": image_bytes,
                "filename": file_storage.filename or f"{eye}-retinal-image",
                "contentType": content_type,
            }
            quality_check = validate_retinal_image(image_bytes)
            if not quality_check["valid"]:
                raise ValueError(quality_check["reason"])
        if not uploads:
            return jsonify({"error": "Upload at least one non-empty retinal image"}), 400
        for upload in uploads.values():
            upload["prediction"] = predict_image(upload["bytes"])
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 422
    except Exception:
        app.logger.exception("Prediction failed")
        return jsonify({"error": "Prediction failed"}), 500

    scan_id = ObjectId()
    uploaded_file_ids = []
    image_records = {}
    grade = max(upload["prediction"]["grade"] for upload in uploads.values())
    confidence = max(
        upload["prediction"].get("confidence", 0)
        for upload in uploads.values()
        if upload["prediction"]["grade"] == grade
    )
    patient_id = f"PT-{uuid.uuid4().hex[:8].upper()}"
    patient = {
        "_id": patient_id,
        "name": patient_name,
        "dob": dob,
        "age": age,
        "gender": form.get("gender", "").strip(),
        "phone": form.get("phone", "").strip(),
        "email": form.get("email", "").strip(),
        "sugar": sugar,
        "history": form.get("history", "").strip(),
        "notes": form.get("notes", "").strip(),
        "date": datetime.now(timezone.utc).date().isoformat(),
        "leftStatus": patient_eye_status(uploads["left"]["prediction"]["grade"]) if "left" in uploads else "Not uploaded",
        "rightStatus": patient_eye_status(uploads["right"]["prediction"]["grade"]) if "right" in uploads else "Not uploaded",
        "aiGrade": grade,
        "doctorStatus": "Pending",
        "doctor": "-",
        "priority": 1 if grade >= 3 else 2 if grade == 2 else 3,
        "description": "",
        "treatment": "",
        "confidence": confidence,
        "findings": [],
        "clinicId": clinic_id,
        "scanId": str(scan_id),
        "createdAt": datetime.now(timezone.utc),
    }
    clinic_updated = False
    local_paths: list[str] = []
    local_filenames: dict[str, str] = {}
    try:
        os.makedirs(SCAN_IMAGE_DIR, exist_ok=True)
        for eye, upload in uploads.items():
            local_filename = f"{scan_id}_{eye}{IMAGE_FILE_EXTENSIONS[upload['contentType']]}"
            local_path = os.path.join(SCAN_IMAGE_DIR, local_filename)
            with open(local_path, "xb") as local_file:
                local_paths.append(local_path)
                local_file.write(upload["bytes"])
            local_filenames[eye] = local_filename
    except OSError:
        app.logger.exception("Could not save an uploaded scan image locally")
        remove_local_scan_files(local_paths)
        return jsonify({"error": "Could not save scan images locally"}), 503

    try:
        for eye, upload in uploads.items():
            file_id = image_bucket.upload_from_stream(
                upload["filename"],
                io.BytesIO(upload["bytes"]),
                metadata={
                    "scanId": str(scan_id),
                    "eye": eye,
                    "contentType": upload["contentType"],
                },
            )
            uploaded_file_ids.append(file_id)
            image_records[eye] = {
                "fileId": file_id,
                "filename": upload["filename"],
                "contentType": upload["contentType"],
                "localFilename": local_filenames[eye],
                "prediction": upload["prediction"],
            }

        patients.insert_one(patient)
        scan_records.insert_one({
            "_id": scan_id,
            "patientId": patient_id,
            "clinicId": clinic_id,
            "createdAt": datetime.now(timezone.utc),
            "images": image_records,
        })
        clinics.update_one({"_id": clinic_id}, {"$inc": {"totalScans": 1}})
        clinic_updated = True
    except PyMongoError:
        app.logger.exception("Could not save the scan to MongoDB")
        try:
            patients.delete_one({"_id": patient_id})
            scan_records.delete_one({"_id": scan_id})
            if clinic_updated:
                clinics.update_one({"_id": clinic_id}, {"$inc": {"totalScans": -1}})
        except PyMongoError:
            app.logger.exception("Could not roll back an incomplete scan")
        for file_id in uploaded_file_ids:
            try:
                image_bucket.delete(file_id)
            except PyMongoError:
                app.logger.exception("Could not clean up an incomplete GridFS image")
        remove_local_scan_files(local_paths)
        return jsonify({"error": "Could not save scan to MongoDB"}), 503

    try:
        log_activity(
            session["user"],
            "Upload",
            f"Submitted scan for {patient_name} ({patient_id})",
        )
    except PyMongoError:
        app.logger.exception("Could not record scan upload activity")

    result = {eye: upload["prediction"] for eye, upload in uploads.items()}
    result["scanId"] = str(scan_id)
    result["patientId"] = patient_id
    result["imageUrls"] = {
        eye: url_for("get_scan_image", scan_id=str(scan_id), eye=eye)
        for eye in uploads
    }
    return jsonify(result)


@app.route("/api/scans/<scan_id>/images/<eye>")
@require_roles("clinic", "doctor", "patient")
def get_scan_image(scan_id: str, eye: str):
    if eye not in ("left", "right") or not ObjectId.is_valid(scan_id):
        return jsonify({"error": "Image not found"}), 404

    scan = scan_records.find_one({"_id": ObjectId(scan_id)})
    user = session["user"]
    if scan is None or (
        user["role"].lower() == "patient" and scan.get("patientId") != user["id"]
    ):
        return jsonify({"error": "Image not found"}), 404
    image_record = scan.get("images", {}).get(eye)
    if image_record is None:
        return jsonify({"error": "Image not found"}), 404

    try:
        image_stream = image_bucket.open_download_stream(image_record["fileId"])
    except NoFile:
        return jsonify({"error": "Image not found"}), 404

    if request.args.get("heatmap", "").lower() == "true":
        try:
            heatmap_bytes = generate_gradcam_heatmap(image_stream.read())
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 422
        except RuntimeError:
            app.logger.exception(
                "Could not generate Grad-CAM heatmap for scan %s, eye %s",
                scan_id,
                eye,
            )
            return jsonify({"error": "Could not generate a heatmap for this image"}), 503
        return send_file(
            io.BytesIO(heatmap_bytes),
            mimetype="image/jpeg",
            download_name=f"{eye}_heatmap.jpg",
            as_attachment=False,
        )

    return send_file(
        image_stream,
        mimetype=image_record["contentType"],
        download_name=image_record["filename"],
        as_attachment=False,
    )


if __name__ == "__main__":
    if sys.argv[1:] == ["create-user"]:
        try:
            create_user_interactively()
        except (ValueError, DuplicateKeyError) as exc:
            raise SystemExit(str(exc)) from exc
        sys.exit(0)
    if len(sys.argv) > 1:
        raise SystemExit("Usage: python app.py [create-user]")
    app.run(
        host=os.environ.get("HOST", "127.0.0.1"),
        port=int(os.environ.get("PORT", "5000")),
        debug=os.environ.get("FLASK_DEBUG", "false").lower() == "true",
    )
