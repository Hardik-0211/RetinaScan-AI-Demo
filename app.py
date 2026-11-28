from __future__ import annotations

import atexit
import hmac
import io
import os
import re
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from functools import wraps
from typing import Any, Callable

import numpy as np
import torch
import torch.nn as nn
from bson import ObjectId
from dotenv import load_dotenv
from flask import Flask, jsonify, redirect, request, send_file, send_from_directory, session, url_for
from gridfs import GridFSBucket
from gridfs.errors import NoFile
from PIL import Image, ImageOps, UnidentifiedImageError
from pymongo import DESCENDING, MongoClient
from pymongo.errors import PyMongoError
from torchvision import models
from werkzeug.exceptions import RequestEntityTooLarge


BASE_DIR = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(BASE_DIR, ".env"))

MAX_IMAGE_SIZE_BYTES = 10 * 1024 * 1024
ALLOWED_IMAGE_FORMATS = {
    "JPEG": "image/jpeg",
    "PNG": "image/png",
    "WEBP": "image/webp",
}
WEIGHTS_PATH = os.path.join(BASE_DIR, "model", "DR_effinetB6_best.pth")
THRESHOLDS = [0.5422, 1.3408, 2.5937, 3.4878]
GRADE_INFO = [
    ("No DR", "Normal"),
    ("Mild NPDR", "Low Risk"),
    ("Moderate NPDR", "Medium Risk"),
    ("Severe NPDR", "High Risk"),
    ("Proliferative DR", "Critical"),
]

DEMO_PATIENTS = [
    {"_id": "PT-10042", "name": "Aarya Patel", "age": 58, "gender": "Female", "phone": "+91 98765 43210", "email": "aarya.p@mail.com", "sugar": "186 mg/dL", "history": "Type 2 Diabetes (12 yrs), Hypertension", "notes": "Previous laser treatment on left eye", "date": "2026-10-01", "leftStatus": "DR Detected", "rightStatus": "Clear", "aiGrade": 2, "doctorStatus": "Reviewed", "doctor": "Dr. Rakesh Sharma", "priority": 2, "treatment": "Pan-retinal photocoagulation recommended. Follow-up in 3 months.", "description": "Moderate NPDR detected in left eye. Right eye appears normal. Recommend close monitoring.", "confidence": 87, "findings": ["Microaneurysms detected in temporal region", "Hard exudates near macula", "Dot-blot hemorrhages in inferior quadrant"]},
    {"_id": "PT-10043", "name": "Rajesh Kumar", "age": 45, "gender": "Male", "phone": "+91 87654 32109", "email": "rajesh.k@mail.com", "sugar": "210 mg/dL", "history": "Type 2 Diabetes (8 yrs)", "notes": "Family history of glaucoma", "date": "2026-10-01", "leftStatus": "DR Detected", "rightStatus": "DR Detected", "aiGrade": 3, "doctorStatus": "Pending", "doctor": "-", "priority": 1, "treatment": "", "description": "", "confidence": 91, "findings": ["Microaneurysms detected in temporal region", "Hard exudates near macula", "Dot-blot hemorrhages in inferior quadrant", "Cotton wool spots observed"]},
    {"_id": "PT-10044", "name": "Sunita Devi", "age": 62, "gender": "Female", "phone": "+91 76543 21098", "email": "sunita.d@mail.com", "sugar": "142 mg/dL", "history": "Type 1 Diabetes (20 yrs), Cataract surgery 2024", "notes": "", "date": "2026-09-30", "leftStatus": "Clear", "rightStatus": "Mild DR", "aiGrade": 1, "doctorStatus": "Reviewed", "doctor": "Dr. Priya Menon", "priority": 3, "treatment": "Monitor blood sugar. Annual retinal screening.", "description": "Mild NPDR in right eye. Few microaneurysms detected. No immediate intervention needed.", "confidence": 83, "findings": ["Microaneurysms detected in temporal region", "Hard exudates near macula"]},
    {"_id": "PT-10045", "name": "Mohammed Farooq", "age": 55, "gender": "Male", "phone": "+91 65432 10987", "email": "farooq.m@mail.com", "sugar": "198 mg/dL", "history": "Type 2 Diabetes (15 yrs), Kidney disease", "notes": "On dialysis twice weekly", "date": "2026-09-30", "leftStatus": "Severe DR", "rightStatus": "DR Detected", "aiGrade": 4, "doctorStatus": "Reviewed", "doctor": "Dr. Rakesh Sharma", "priority": 1, "treatment": "Urgent referral to vitreoretinal specialist. Anti-VEGF injections recommended.", "description": "Proliferative DR in left eye with neovascularization. Moderate NPDR in right eye.", "confidence": 96, "findings": ["Microaneurysms detected in temporal region", "Hard exudates near macula", "Dot-blot hemorrhages in inferior quadrant", "Cotton wool spots observed", "Neovascularization at disc (NVD)"]},
    {"_id": "PT-10046", "name": "Lakshmi Narayan", "age": 48, "gender": "Female", "phone": "+91 54321 09876", "email": "lakshmi.n@mail.com", "sugar": "156 mg/dL", "history": "Type 2 Diabetes (5 yrs)", "notes": "First screening", "date": "2026-09-29", "leftStatus": "Clear", "rightStatus": "Clear", "aiGrade": 0, "doctorStatus": "Reviewed", "doctor": "Dr. Priya Menon", "priority": 4, "treatment": "No treatment needed. Annual follow-up recommended.", "description": "No signs of diabetic retinopathy in either eye. Healthy retinal appearance.", "confidence": 78, "findings": ["Microaneurysms detected in temporal region"]},
    {"_id": "PT-10047", "name": "Vikram Singh", "age": 67, "gender": "Male", "phone": "+91 43210 98765", "email": "vikram.s@mail.com", "sugar": "224 mg/dL", "history": "Type 2 Diabetes (18 yrs), Stroke 2023", "notes": "Poor sugar control", "date": "2026-10-02", "leftStatus": "DR Detected", "rightStatus": "Severe DR", "aiGrade": 3, "doctorStatus": "Pending", "doctor": "-", "priority": 1, "treatment": "", "description": "", "confidence": 92, "findings": ["Microaneurysms detected in temporal region", "Hard exudates near macula", "Dot-blot hemorrhages in inferior quadrant", "Cotton wool spots observed"]},
    {"_id": "PT-10048", "name": "Anita Sharma", "age": 52, "gender": "Female", "phone": "+91 32109 87654", "email": "anita.s@mail.com", "sugar": "175 mg/dL", "history": "Type 2 Diabetes (10 yrs)", "notes": "Allergic to fluorescein", "date": "2026-10-02", "leftStatus": "Mild DR", "rightStatus": "Clear", "aiGrade": 1, "doctorStatus": "Pending", "doctor": "-", "priority": 3, "treatment": "", "description": "", "confidence": 84, "findings": ["Microaneurysms detected in temporal region", "Hard exudates near macula"]},
    {"_id": "PT-10049", "name": "Deepak Verma", "age": 61, "gender": "Male", "phone": "+91 21098 76543", "email": "deepak.v@mail.com", "sugar": "190 mg/dL", "history": "Type 2 Diabetes (14 yrs), Hypertension", "notes": "", "date": "2026-10-02", "leftStatus": "DR Detected", "rightStatus": "DR Detected", "aiGrade": 2, "doctorStatus": "Pending", "doctor": "-", "priority": 2, "treatment": "", "description": "", "confidence": 88, "findings": ["Microaneurysms detected in temporal region", "Hard exudates near macula", "Dot-blot hemorrhages in inferior quadrant"]},
]

DEMO_DOCTORS = [
    {"_id": "DR-001", "name": "Dr. Rakesh Sharma", "spec": "Vitreoretinal Surgeon", "status": "online", "casesToday": 12, "currentCase": "PT-10047", "avatar": "RS"},
    {"_id": "DR-002", "name": "Dr. Priya Menon", "spec": "Ophthalmologist", "status": "online", "casesToday": 8, "currentCase": None, "avatar": "PM"},
    {"_id": "DR-003", "name": "Dr. Arun Joshi", "spec": "Retina Specialist", "status": "offline", "casesToday": 5, "currentCase": None, "avatar": "AJ"},
    {"_id": "DR-004", "name": "Dr. Kavita Reddy", "spec": "Ophthalmologist", "status": "online", "casesToday": 10, "currentCase": "PT-10049", "avatar": "KR"},
    {"_id": "DR-005", "name": "Dr. Sanjay Gupta", "spec": "Vitreoretinal Surgeon", "status": "busy", "casesToday": 15, "currentCase": "PT-10043", "avatar": "SG"},
    {"_id": "DR-006", "name": "Dr. Neha Kapoor", "spec": "Retina Specialist", "status": "offline", "casesToday": 0, "currentCase": None, "avatar": "NK"},
]

DEMO_CLINICS = [
    {"_id": "CL-001", "name": "Retina Care Clinic, Mumbai", "active": True, "totalScans": 342},
    {"_id": "CL-002", "name": "Eye Health Centre, Delhi", "active": True, "totalScans": 215},
    {"_id": "CL-003", "name": "Vision Plus, Bangalore", "active": True, "totalScans": 189},
]

DEMO_ACTIVITY = [
    {"_id": "seed-activity-1", "timestamp": "2026-10-03 10:32", "user": "Retina Care Clinic", "role": "Clinic", "action": "Upload", "details": "Submitted scan for Deepak Verma (PT-10049)"},
    {"_id": "seed-activity-2", "timestamp": "2026-10-03 10:28", "user": "Dr. Rakesh Sharma", "role": "Doctor", "action": "Approve", "details": "Approved case PT-10042 (Aarya Patel)"},
    {"_id": "seed-activity-3", "timestamp": "2026-10-03 10:15", "user": "Eye Health Centre", "role": "Clinic", "action": "Upload", "details": "Submitted scan for Anita Sharma (PT-10048)"},
    {"_id": "seed-activity-4", "timestamp": "2026-10-03 09:55", "user": "Dr. Priya Menon", "role": "Doctor", "action": "Approve", "details": "Approved case PT-10044 (Sunita Devi)"},
    {"_id": "seed-activity-5", "timestamp": "2026-10-03 09:40", "user": "Dr. Kavita Reddy", "role": "Doctor", "action": "Login", "details": "Went online"},
    {"_id": "seed-activity-6", "timestamp": "2026-10-02 18:30", "user": "Admin User", "role": "Admin", "action": "Config", "details": "Updated AI model to v3.2"},
    {"_id": "seed-activity-7", "timestamp": "2026-10-02 16:20", "user": "Dr. Sanjay Gupta", "role": "Doctor", "action": "Approve", "details": "Approved case PT-10045 (Mohammed Farooq)"},
    {"_id": "seed-activity-8", "timestamp": "2026-10-02 14:10", "user": "Vision Plus Clinic", "role": "Clinic", "action": "Upload", "details": "Submitted scan for Vikram Singh (PT-10047)"},
]

ROLE_USERS = {
    "patient": {"name": "Aarya Patel", "role": "Patient", "id": "PT-10042"},
    "clinic": {"name": "Retina Care Clinic", "role": "Clinic", "id": "CL-001"},
    "doctor": {"name": "Dr. Rakesh Sharma", "role": "Doctor", "id": "DR-001"},
    "admin": {"name": "Admin User", "role": "Admin", "id": "AD-001"},
}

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
try:
    mongo_client.admin.command("ping")
    scan_records.create_index([("createdAt", DESCENDING)])
    patients.create_index([("date", DESCENDING)])
    doctors.create_index([("status", 1)])
    activity_log.create_index([("createdAt", DESCENDING)])
    for collection, documents in (
        (patients, DEMO_PATIENTS),
        (doctors, DEMO_DOCTORS),
        (clinics, DEMO_CLINICS),
        (activity_log, DEMO_ACTIVITY),
    ):
        for document in documents:
            seed_document = document.copy()
            if collection is activity_log:
                seed_document["createdAt"] = datetime.strptime(
                    document["timestamp"], "%Y-%m-%d %H:%M"
                ).replace(tzinfo=timezone.utc)
            collection.update_one(
                {"_id": seed_document["_id"]},
                {"$setOnInsert": seed_document},
                upsert=True,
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


def serialize_document(document: dict[str, Any] | None) -> dict[str, Any] | None:
    if document is None:
        return None
    result = {key: value for key, value in document.items() if key != "_id"}
    result["id"] = str(document["_id"])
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


def predict_image(image_bytes: bytes) -> dict[str, Any]:
    if model is None:
        raise RuntimeError("Model weights are not available")

    image = Image.open(io.BytesIO(image_bytes)).convert("RGB")
    tensor = ben_graham_preprocess(image)
    with torch.no_grad():
        raw_prediction = float(model(tensor).item())

    grade = grade_prediction(raw_prediction)
    label, severity = GRADE_INFO[grade]
    return {
        "grade": grade,
        "label": label,
        "severity": severity,
        "rawPrediction": round(raw_prediction, 4),
        "model": "EfficientNet-B6",
    }


def patient_eye_status(grade: int) -> str:
    return ("Clear", "Mild DR", "DR Detected", "Severe DR", "Severe DR")[grade]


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
    email = str(data.get("email", ""))
    password = str(data.get("password", ""))
    expected_email = os.environ.get("DEMO_EMAIL", "demo@retinascan.ai")
    expected_password = os.environ.get("DEMO_PASSWORD", "demo1234")

    if role not in ROLE_USERS or not (
        hmac.compare_digest(email.encode("utf-8"), expected_email.encode("utf-8"))
        and hmac.compare_digest(password.encode("utf-8"), expected_password.encode("utf-8"))
    ):
        return jsonify({"error": "Invalid demo credentials or role"}), 401

    user = ROLE_USERS[role].copy()
    session.clear()
    session["user"] = user
    session.permanent = True
    try:
        log_activity(user, "Login", f"Signed in as {user['role']}")
    except PyMongoError:
        app.logger.exception("Could not record login activity")
    return jsonify({"user": user})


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
    documents = patients.find(query).sort("date", DESCENDING)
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
    doctor_id = session["user"]["id"]
    if session["user"]["role"].lower() == "admin":
        doctor_id = ROLE_USERS["doctor"]["id"]
    doctor = doctors.find_one({"_id": doctor_id})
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
    doctor_id = user["id"] if user["role"].lower() == "doctor" else ROLE_USERS["doctor"]["id"]
    doctors.update_one({"_id": doctor_id}, {"$set": {"status": status}})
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

    update: dict[str, Any] = {
        "doctorStatus": "Reviewed" if action == "approve" else "Rejected",
        "doctor": session["user"]["name"],
        "description": notes,
        "treatment": treatment,
        "reviewedAt": datetime.now(timezone.utc),
    }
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
    return jsonify({"patient": serialize_document(patient)})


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
        age = int(form.get("age", ""))
    except ValueError:
        return jsonify({"error": "Age must be a whole number"}), 400
    if not 1 <= age <= 120:
        return jsonify({"error": "Age must be between 1 and 120"}), 400
    if form.get("gender", "").strip() not in {"Male", "Female", "Other"}:
        return jsonify({"error": "Select a valid gender"}), 400
    if not form.get("phone", "").strip() or not form.get("sugar", "").strip():
        return jsonify({"error": "Phone number and blood sugar are required"}), 400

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
                "prediction": predict_image(image_bytes),
            }
        if not uploads:
            return jsonify({"error": "Upload at least one non-empty retinal image"}), 400
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 422
    except Exception:
        app.logger.exception("Prediction failed")
        return jsonify({"error": "Prediction failed"}), 500

    scan_id = ObjectId()
    uploaded_file_ids = []
    image_records = {}
    grade = max(upload["prediction"]["grade"] for upload in uploads.values())
    patient_id = f"PT-{uuid.uuid4().hex[:8].upper()}"
    patient = {
        "_id": patient_id,
        "name": patient_name,
        "age": age,
        "gender": form.get("gender", "").strip(),
        "phone": form.get("phone", "").strip(),
        "email": form.get("email", "").strip(),
        "sugar": form.get("sugar", "").strip(),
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
        "confidence": 0,
        "findings": [],
        "clinicId": clinic_id,
        "scanId": str(scan_id),
        "createdAt": datetime.now(timezone.utc),
    }
    clinic_updated = False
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

    return send_file(
        image_stream,
        mimetype=image_record["contentType"],
        download_name=image_record["filename"],
        as_attachment=False,
    )


if __name__ == "__main__":
    app.run(
        host=os.environ.get("HOST", "127.0.0.1"),
        port=int(os.environ.get("PORT", "5000")),
        debug=os.environ.get("FLASK_DEBUG", "false").lower() == "true",
    )
