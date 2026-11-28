import io
import os
import unittest
import uuid
from unittest.mock import patch

import app
from gridfs import GridFSBucket
from PIL import Image


class ScanStorageTests(unittest.TestCase):
    def setUp(self):
        self.database_name = f"retinascan_test_{uuid.uuid4().hex}"
        self.database = app.mongo_client[self.database_name]
        self.scan_records = self.database["scans"]
        self.image_bucket = GridFSBucket(self.database)
        self.patients = self.database["patients"]
        self.activity_log = self.database["activity"]
        self.clinics = self.database["clinics"]
        self.scan_records.create_index([("createdAt", -1)])
        self.scan_records_patch = patch.object(app, "scan_records", self.scan_records)
        self.image_bucket_patch = patch.object(app, "image_bucket", self.image_bucket)
        self.patients_patch = patch.object(app, "patients", self.patients)
        self.activity_log_patch = patch.object(app, "activity_log", self.activity_log)
        self.clinics_patch = patch.object(app, "clinics", self.clinics)
        self.predict_patch = patch(
            "app.predict_image",
            return_value={
                "grade": 0,
                "label": "No DR",
                "severity": "Normal",
                "rawPrediction": 0.1,
                "model": "EfficientNet-B6",
            },
        )
        self.scan_records_patch.start()
        self.image_bucket_patch.start()
        self.patients_patch.start()
        self.activity_log_patch.start()
        self.clinics_patch.start()
        self.predict_patch.start()
        self.clinics.insert_one({
            "_id": "CL-001",
            "name": "Test Clinic",
            "active": True,
            "totalScans": 0,
        })
        self.client = app.app.test_client()
        self.login("clinic")

    def tearDown(self):
        self.predict_patch.stop()
        self.activity_log_patch.stop()
        self.patients_patch.stop()
        self.clinics_patch.stop()
        self.image_bucket_patch.stop()
        self.scan_records_patch.stop()
        app.mongo_client.drop_database(self.database_name)

    def login(self, role):
        response = self.client.post(
            "/api/login",
            json={
                "role": role,
                "email": os.environ.get("DEMO_EMAIL", "demo@retinascan.ai"),
                "password": os.environ.get("DEMO_PASSWORD", "demo1234"),
            },
        )
        self.assertEqual(response.status_code, 200)

    def test_uploaded_image_is_saved_and_retrievable(self):
        image_buffer = io.BytesIO()
        Image.new("RGB", (4, 4), color="red").save(image_buffer, format="PNG")
        image_bytes = image_buffer.getvalue()

        response = self.client.post(
            "/api/predict",
            data={
                "left": (io.BytesIO(image_bytes), "left.png"),
                "right": (io.BytesIO(image_bytes), "right.png"),
                "patientName": "Test Patient",
                "age": "40",
                "phone": "+91 00000 00000",
                "gender": "Other",
                "sugar": "100 mg/dL",
            },
            content_type="multipart/form-data",
        )

        self.assertEqual(response.status_code, 200)
        result = response.get_json()
        self.assertEqual(result["left"]["grade"], 0)
        self.assertEqual(result["right"]["grade"], 0)
        self.assertIn("scanId", result)
        self.assertIn("patientId", result)
        self.assertEqual(self.scan_records.count_documents({}), 1)
        patient = self.patients.find_one({"_id": result["patientId"]})
        self.assertEqual(patient["name"], "Test Patient")
        self.assertEqual(patient["doctorStatus"], "Pending")

        for eye in ("left", "right"):
            image_response = self.client.get(result["imageUrls"][eye])
            self.assertEqual(image_response.status_code, 200)
            self.assertEqual(image_response.data, image_bytes)
            self.assertEqual(image_response.mimetype, "image/png")

    def test_rejects_non_image_upload(self):
        response = self.client.post(
            "/api/predict",
            data={
                "left": (io.BytesIO(b"not an image"), "left.png"),
                "patientName": "Test Patient",
                "age": "40",
                "phone": "+91 00000 00000",
                "gender": "Other",
                "sugar": "100 mg/dL",
            },
            content_type="multipart/form-data",
        )

        self.assertEqual(response.status_code, 422)
        self.assertEqual(self.scan_records.count_documents({}), 0)

    def test_requires_login_for_patient_data(self):
        self.client.post("/api/logout")
        response = self.client.get("/api/patients")
        self.assertEqual(response.status_code, 401)

    def test_invalid_login_does_not_create_session(self):
        self.client.post("/api/logout")
        response = self.client.post(
            "/api/login",
            json={
                "role": "clinic",
                "email": "demo@retinascan.ai",
                "password": "incorrect",
            },
        )
        self.assertEqual(response.status_code, 401)
        self.assertEqual(self.client.get("/api/session").status_code, 401)

    def test_role_pages_and_env_file_are_not_public(self):
        clinic_page = self.client.get("/clinic.html")
        doctor_page = self.client.get("/doctor.html")
        env_file = self.client.get("/.env")
        self.assertEqual(clinic_page.status_code, 200)
        self.assertEqual(doctor_page.status_code, 302)
        self.assertEqual(env_file.status_code, 404)
        clinic_page.close()
        doctor_page.close()
        env_file.close()

    def test_review_is_persisted_and_requires_doctor_role(self):
        self.patients.insert_one({
            "_id": "PT-TEST",
            "name": "Review Test",
            "doctorStatus": "Pending",
            "aiGrade": 1,
        })
        self.login("doctor")
        response = self.client.post(
            "/api/patients/PT-TEST/review",
            json={
                "description": "Review completed",
                "treatment": "Follow up",
                "action": "approve",
                "grade": 2,
            },
        )
        self.assertEqual(response.status_code, 200)
        patient = self.patients.find_one({"_id": "PT-TEST"})
        self.assertEqual(patient["doctorStatus"], "Reviewed")
        self.assertEqual(patient["aiGrade"], 2)

    def test_health_reports_mongodb_connection(self):
        response = self.client.get("/api/health")

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json()["databaseConnected"])

    def test_oversized_request_returns_json_error(self):
        max_content_length = app.app.config["MAX_CONTENT_LENGTH"]
        app.app.config["MAX_CONTENT_LENGTH"] = 4
        try:
            response = self.client.post(
                "/api/predict",
                data=b"12345",
                content_type="application/octet-stream",
            )
        finally:
            app.app.config["MAX_CONTENT_LENGTH"] = max_content_length

        self.assertEqual(response.status_code, 413)
        self.assertIn("error", response.get_json())


if __name__ == "__main__":
    unittest.main()
