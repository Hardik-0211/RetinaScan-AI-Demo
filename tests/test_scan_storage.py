import io
import tempfile
import unittest
import uuid
from datetime import date
from pathlib import Path
from unittest.mock import patch

import app
from gridfs import GridFSBucket
from PIL import Image, ImageFilter
from werkzeug.security import generate_password_hash


class PatientDataTests(unittest.TestCase):
    def test_patient_age_is_calculated_from_date_of_birth(self):
        dob, age = app.parse_patient_dob("2000-06-15", today=date(2026, 6, 15))
        self.assertEqual(dob, "2000-06-15")
        self.assertEqual(age, 26)
        self.assertEqual(
            app.parse_patient_dob("2000-06-15", today=date(2026, 6, 14))[1],
            25,
        )

    def test_patient_date_of_birth_rejects_invalid_and_out_of_range_dates(self):
        for value, today in (
            ("2026-02-30", date(2026, 6, 15)),
            ("2027-01-01", date(2026, 6, 15)),
            ("1800-01-01", date(2026, 6, 15)),
        ):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    app.parse_patient_dob(value, today=today)

    def test_fasting_blood_sugar_classification_boundaries(self):
        cases = (
            ("50 mg/dL", "Hypoglycemia", "Dangerously low"),
            ("69.9", "Hypoglycemia", "Dangerously low"),
            ("70", "Normal fasting", "Normal"),
            ("99", "Normal fasting", "Normal"),
            ("100", "Prediabetes fasting", "Elevated"),
            ("125", "Prediabetes fasting", "Elevated"),
            ("126", "High", "Diabetes range / elevated"),
            ("199", "High", "Diabetes range / elevated"),
            ("200", "Very high", "High"),
            ("299", "Very high", "High"),
            ("300", "Extremely high", "Urgent attention"),
            ("401 mg/dL", "Extremely high", "Urgent attention"),
        )
        for value, condition, severity in cases:
            with self.subTest(value=value):
                self.assertEqual(
                    app.classify_blood_sugar(value),
                    {"condition": condition, "severity": severity},
                )

    def test_invalid_blood_sugar_is_not_classified(self):
        self.assertEqual(
            app.classify_blood_sugar("Not provided"),
            {"condition": "Not classified", "severity": "No numeric reading"},
        )
        self.assertEqual(app.normalize_blood_sugar(""), "Not provided")
        with self.assertRaises(ValueError):
            app.normalize_blood_sugar("not a number", required=True)


class ScanStorageTests(unittest.TestCase):
    def setUp(self):
        self.database_name = f"retinascan_test_{uuid.uuid4().hex}"
        self.upload_directory = tempfile.TemporaryDirectory()
        self.scan_image_dir_patch = patch.object(
            app,
            "SCAN_IMAGE_DIR",
            self.upload_directory.name,
        )
        self.scan_image_dir_patch.start()
        self.database = app.mongo_client[self.database_name]
        self.scan_records = self.database["scans"]
        self.image_bucket = GridFSBucket(self.database)
        self.patients = self.database["patients"]
        self.activity_log = self.database["activity"]
        self.clinics = self.database["clinics"]
        self.doctors = self.database["doctors"]
        self.users = self.database["users"]
        self.scan_records.create_index([("createdAt", -1)])
        self.users.create_index([("username", 1), ("role", 1)], unique=True)
        self.scan_records_patch = patch.object(app, "scan_records", self.scan_records)
        self.image_bucket_patch = patch.object(app, "image_bucket", self.image_bucket)
        self.patients_patch = patch.object(app, "patients", self.patients)
        self.activity_log_patch = patch.object(app, "activity_log", self.activity_log)
        self.clinics_patch = patch.object(app, "clinics", self.clinics)
        self.doctors_patch = patch.object(app, "doctors", self.doctors)
        self.users_patch = patch.object(app, "users", self.users)
        self.predict_patch = patch(
            "app.predict_image",
            return_value={
                "grade": 0,
                "label": "No DR",
                "severity": "Normal",
                "confidence": 82,
                "rawPrediction": 0.1,
                "model": "EfficientNet-B6",
            },
        )
        self.scan_records_patch.start()
        self.image_bucket_patch.start()
        self.patients_patch.start()
        self.activity_log_patch.start()
        self.clinics_patch.start()
        self.doctors_patch.start()
        self.users_patch.start()
        self.predict_mock = self.predict_patch.start()
        self.test_username = "test@example.com"
        self.test_password = "test-password"
        test_profiles = {
            "patient": {"name": "Test Patient", "id": "PT-TEST"},
            "clinic": {"name": "Test Clinic", "id": "CL-001"},
            "doctor": {"name": "Test Doctor", "id": "DR-001"},
            "admin": {"name": "Test Admin", "id": "AD-001"},
        }
        for role, profile in test_profiles.items():
            self.users.insert_one({
                "username": self.test_username,
                "passwordHash": generate_password_hash(self.test_password),
                "role": role,
                "name": profile["name"],
                "recordId": profile["id"],
                "active": True,
            })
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
        self.users_patch.stop()
        self.doctors_patch.stop()
        self.activity_log_patch.stop()
        self.patients_patch.stop()
        self.clinics_patch.stop()
        self.image_bucket_patch.stop()
        self.scan_records_patch.stop()
        app.mongo_client.drop_database(self.database_name)
        self.scan_image_dir_patch.stop()
        self.upload_directory.cleanup()

    def login(self, role):
        response = self.client.post(
            "/api/login",
            json={
                "role": role,
                "username": self.test_username,
                "password": self.test_password,
            },
        )
        self.assertEqual(response.status_code, 200)

    def test_uploaded_image_is_saved_and_retrievable(self):
        image_bytes = (Path(app.RETINAL_REFERENCE_DIR) / "Image_01L.jpg").read_bytes()

        response = self.client.post(
            "/api/predict",
            data={
                "left": (io.BytesIO(image_bytes), "left.jpg"),
                "right": (io.BytesIO(image_bytes), "right.jpg"),
                "patientName": "Test Patient",
                "dob": "1980-01-01",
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
        scan = self.scan_records.find_one({"patientId": result["patientId"]})
        patient = self.patients.find_one({"_id": result["patientId"]})
        self.assertEqual(patient["name"], "Test Patient")
        self.assertEqual(patient["dob"], "1980-01-01")
        self.assertEqual(patient["age"], app.parse_patient_dob("1980-01-01")[1])
        self.assertEqual(patient["sugar"], "100 mg/dL")
        self.assertEqual(patient["doctorStatus"], "Pending")
        self.assertEqual(patient["confidence"], 82)
        self.assertEqual(result["left"]["confidence"], 82)
        patient_response = self.client.get(f"/api/patients/{result['patientId']}")
        self.assertEqual(
            patient_response.get_json()["patient"]["sugarAssessment"],
            {"condition": "Prediabetes fasting", "severity": "Elevated"},
        )

        for eye in ("left", "right"):
            local_filename = scan["images"][eye]["localFilename"]
            local_image = Path(self.upload_directory.name) / local_filename
            self.assertEqual(local_image.read_bytes(), image_bytes)
            image_response = self.client.get(result["imageUrls"][eye])
            self.assertEqual(image_response.status_code, 200)
            self.assertEqual(image_response.data, image_bytes)
            self.assertEqual(image_response.mimetype, "image/jpeg")

        with patch("app.generate_gradcam_heatmap", return_value=image_bytes) as generate_heatmap:
            heatmap_response = self.client.get(f"{result['imageUrls']['left']}?heatmap=true")

        self.assertEqual(heatmap_response.status_code, 200)
        self.assertEqual(heatmap_response.mimetype, "image/jpeg")
        generate_heatmap.assert_called_once_with(image_bytes)

    def test_patient_list_backfills_confidence_from_saved_scan_predictions(self):
        scan_id = app.ObjectId()
        self.patients.insert_one({
            "_id": "PT-LEGACY",
            "name": "Legacy Patient",
            "doctorStatus": "Pending",
            "aiGrade": 2,
            "confidence": 0,
            "scanId": str(scan_id),
        })
        self.scan_records.insert_one({
            "_id": scan_id,
            "patientId": "PT-LEGACY",
            "images": {
                "left": {"prediction": {"grade": 2, "rawPrediction": 2.0}},
                "right": {"prediction": {"grade": 1, "rawPrediction": 1.0}},
            },
        })
        self.login("doctor")

        response = self.client.get("/api/patients")

        expected_confidence = app.demo_confidence_score(2.0)
        listed_patient = response.get_json()["patients"][0]
        self.assertEqual(listed_patient["confidence"], expected_confidence)
        stored_patient = self.patients.find_one({"_id": "PT-LEGACY"})
        self.assertEqual(stored_patient["confidence"], expected_confidence)

    def test_gradcam_generates_an_overlay_from_uploaded_image(self):
        class TinyGradCamModel(app.nn.Module):
            def __init__(self):
                super().__init__()
                self.features = app.nn.Sequential(
                    app.nn.Conv2d(3, 1, kernel_size=1, bias=False),
                )
                with app.torch.no_grad():
                    self.features[0].weight.fill_(1)

            def forward(self, image):
                return self.features(image).mean(dim=(2, 3))

        model = TinyGradCamModel().eval()
        image_bytes = (Path(app.RETINAL_REFERENCE_DIR) / "Image_01L.jpg").read_bytes()
        with patch.object(app, "model", model), patch.object(app, "device", app.torch.device("cpu")):
            heatmap_bytes = app.generate_gradcam_heatmap(image_bytes)

        with Image.open(io.BytesIO(heatmap_bytes)) as heatmap:
            self.assertEqual(heatmap.format, "JPEG")
            self.assertEqual(heatmap.size, (600, 600))

    def test_quality_check_accepts_reference_fundus_image(self):
        image_bytes = (Path(app.RETINAL_REFERENCE_DIR) / "Image_01L.jpg").read_bytes()
        response = self.client.post(
            "/api/validate-image",
            data={"image": (io.BytesIO(image_bytes), "retina.jpg")},
            content_type="multipart/form-data",
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json()["valid"])

    def test_demo_confidence_increases_with_margin_from_grade_boundary(self):
        boundary = app.THRESHOLDS[0]
        midpoint = (app.THRESHOLDS[0] + app.THRESHOLDS[1]) / 2

        self.assertEqual(app.demo_confidence_score(boundary), 50)
        self.assertEqual(app.demo_confidence_score(midpoint), 100)

    def test_reference_features_refresh_when_new_images_are_added(self):
        sample_image = (Path(app.RETINAL_REFERENCE_DIR) / "Image_01L.jpg").read_bytes()
        with tempfile.TemporaryDirectory() as reference_directory:
            Path(reference_directory, "first.jpg").write_bytes(sample_image)
            with patch.object(app, "RETINAL_REFERENCE_DIR", reference_directory):
                self.assertEqual(len(app.retinal_reference_features()), 1)
                Path(reference_directory, "second.jpeg").write_bytes(sample_image)
                self.assertEqual(len(app.retinal_reference_features()), 2)

    def test_quality_check_rejects_mask_and_blurry_image(self):
        mask_path = Path(app.BASE_DIR) / "Masks" / "Image_01L_1stHO.png"
        mask_bytes = mask_path.read_bytes()
        mask_response = self.client.post(
            "/api/validate-image",
            data={"image": (io.BytesIO(mask_bytes), "mask.png")},
            content_type="multipart/form-data",
        )
        self.assertFalse(mask_response.get_json()["valid"])

        reference_path = Path(app.RETINAL_REFERENCE_DIR) / "Image_01L.jpg"
        with Image.open(reference_path) as image:
            blurred = image.filter(ImageFilter.GaussianBlur(radius=2))
        blurred_buffer = io.BytesIO()
        blurred.save(blurred_buffer, format="JPEG")
        blur_response = self.client.post(
            "/api/validate-image",
            data={"image": (io.BytesIO(blurred_buffer.getvalue()), "blurred.jpg")},
            content_type="multipart/form-data",
        )

        self.assertFalse(blur_response.get_json()["valid"])
        self.assertIn("blurred", blur_response.get_json()["reason"].lower())

    def test_predict_rejects_blurry_image_before_inference_or_storage(self):
        reference_path = Path(app.RETINAL_REFERENCE_DIR) / "Image_01L.jpg"
        with Image.open(reference_path) as image:
            blurred = image.filter(ImageFilter.GaussianBlur(radius=2))
        blurred_buffer = io.BytesIO()
        blurred.save(blurred_buffer, format="JPEG")

        response = self.client.post(
            "/api/predict",
            data={
                "left": (io.BytesIO(blurred_buffer.getvalue()), "blurred.jpg"),
                "patientName": "Test Patient",
                "dob": "1980-01-01",
                "phone": "+91 00000 00000",
                "gender": "Other",
                "sugar": "100 mg/dL",
            },
            content_type="multipart/form-data",
        )

        self.assertEqual(response.status_code, 422)
        self.assertIn("blurred", response.get_json()["error"].lower())
        self.predict_mock.assert_not_called()
        self.assertEqual(self.scan_records.count_documents({}), 0)
        self.assertEqual(self.patients.count_documents({}), 0)
        self.assertEqual(list(Path(self.upload_directory.name).iterdir()), [])

    def test_rejects_non_image_upload(self):
        response = self.client.post(
            "/api/predict",
            data={
                "left": (io.BytesIO(b"not an image"), "left.png"),
                "patientName": "Test Patient",
                "dob": "1980-01-01",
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
                "username": self.test_username,
                "password": "incorrect",
            },
        )
        self.assertEqual(response.status_code, 401)
        self.assertEqual(self.client.get("/api/session").status_code, 401)

    def test_login_uses_database_role_and_hashed_password(self):
        self.client.post("/api/logout")
        app.create_user_account(
            "NEW-DOCTOR",
            "new-password",
            "doctor",
            "New Doctor",
            "DR-001",
        )

        response = self.client.post(
            "/api/login",
            json={
                "role": "doctor",
                "username": "NEW-DOCTOR",
                "password": "new-password",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["user"], {
            "name": "New Doctor",
            "role": "Doctor",
            "id": "DR-001",
        })
        stored_account = self.users.find_one({"username": "new-doctor"})
        self.assertNotIn("password", stored_account)
        self.assertNotEqual(stored_account["passwordHash"], "new-password")

    def test_signup_endpoint_is_not_available(self):
        response = self.client.post("/api/signup", json={})
        self.assertEqual(response.status_code, 404)

    def test_admin_can_create_patient_doctor_and_clinic_accounts(self):
        self.login("admin")
        requests = (
            {
                "role": "patient",
                "username": "new-patient",
                "password": "patient-password",
                "name": "New Patient",
                "dob": "1984-05-10",
                "gender": "Other",
                "phone": "555-0100",
            },
            {
                "role": "doctor",
                "username": "new-doctor",
                "password": "doctor-password",
                "name": "New Doctor",
                "specialty": "Ophthalmology",
            },
            {
                "role": "clinic",
                "username": "new-clinic",
                "password": "clinic-password",
                "name": "New Clinic",
            },
        )

        created = {}
        for request_data in requests:
            response = self.client.post("/api/admin/users", json=request_data)
            self.assertEqual(response.status_code, 201)
            created[request_data["role"]] = response.get_json()["user"]

        patient_id = created["patient"]["recordId"]
        doctor_id = created["doctor"]["recordId"]
        clinic_id = created["clinic"]["recordId"]
        self.assertTrue(patient_id.startswith("PT-"))
        self.assertTrue(doctor_id.startswith("DR-"))
        self.assertTrue(clinic_id.startswith("CL-"))
        patient_profile = self.patients.find_one({"_id": patient_id})
        self.assertEqual(patient_profile["dob"], "1984-05-10")
        self.assertEqual(patient_profile["age"], app.parse_patient_dob("1984-05-10")[1])
        self.assertIsNone(patient_profile["aiGrade"])
        self.assertEqual(self.doctors.find_one({"_id": doctor_id})["status"], "offline")
        self.assertEqual(self.clinics.find_one({"_id": clinic_id})["totalScans"], 0)

        users_response = self.client.get("/api/admin/users")
        self.assertEqual(users_response.status_code, 200)
        accounts = users_response.get_json()["users"]
        self.assertTrue(any(account["username"] == "new-doctor" for account in accounts))
        self.assertTrue(all("passwordHash" not in account for account in accounts))

        self.client.post("/api/logout")
        patient_login = self.client.post(
            "/api/login",
            json={
                "role": "patient",
                "username": "new-patient",
                "password": "patient-password",
            },
        )
        self.assertEqual(patient_login.status_code, 200)
        patient_response = self.client.get(f"/api/patients/{patient_id}")
        self.assertEqual(patient_response.status_code, 200)
        self.assertEqual(patient_response.get_json()["patient"]["doctorStatus"], "Not screened")

    def test_non_admin_cannot_manage_user_accounts(self):
        response = self.client.get("/api/admin/users")
        self.assertEqual(response.status_code, 403)

    def test_bootstrap_admin_credentials_are_applied(self):
        self.client.post("/api/logout")
        self.users.insert_one({
            "username": "admin",
            "passwordHash": generate_password_hash("old-password"),
            "role": "admin",
            "name": "Old Admin",
            "recordId": "AD-001",
            "active": True,
        })
        app.bootstrap_admin_account("ADMIN", "admin")

        response = self.client.post(
            "/api/login",
            json={"role": "admin", "username": "admin", "password": "admin"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["user"]["role"], "Admin")

    def test_role_pages_and_env_file_are_not_public(self):
        (Path(self.upload_directory.name) / "private.jpg").write_bytes(b"private image")
        clinic_page = self.client.get("/clinic.html")
        doctor_page = self.client.get("/doctor.html")
        env_file = self.client.get("/.env")
        local_image = self.client.get("/uploads/private.jpg")
        self.assertEqual(clinic_page.status_code, 200)
        self.assertEqual(doctor_page.status_code, 302)
        self.assertEqual(env_file.status_code, 404)
        self.assertEqual(local_image.status_code, 404)
        clinic_page.close()
        doctor_page.close()
        env_file.close()
        local_image.close()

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
        self.assertFalse(response.get_json()["notification"]["emailSent"])

    def test_rejection_requires_and_persists_a_reason(self):
        self.patients.insert_one({
            "_id": "PT-REJECT",
            "name": "Reject Test",
            "doctorStatus": "Pending",
            "aiGrade": 1,
        })
        self.login("doctor")
        review_data = {
            "description": "Please submit a clearer retinal image.",
            "treatment": "Repeat retinal screening.",
            "action": "reject",
        }

        missing_reason = self.client.post(
            "/api/patients/PT-REJECT/review",
            json=review_data,
        )
        self.assertEqual(missing_reason.status_code, 400)
        self.assertEqual(
            self.patients.find_one({"_id": "PT-REJECT"})["doctorStatus"],
            "Pending",
        )

        review_data["rejectionReason"] = "image_quality"
        response = self.client.post(
            "/api/patients/PT-REJECT/review",
            json=review_data,
        )

        self.assertEqual(response.status_code, 200)
        patient = self.patients.find_one({"_id": "PT-REJECT"})
        self.assertEqual(patient["doctorStatus"], "Rejected")
        self.assertEqual(
            patient["rejectionReason"],
            app.REJECTION_REASON_LABELS["image_quality"],
        )

    def test_review_sends_updated_report_to_patient(self):
        self.patients.insert_one({
            "_id": "PT-EMAIL",
            "name": "Email Test",
            "email": "patient@example.com",
            "date": "2026-11-28",
            "doctorStatus": "Pending",
            "aiGrade": 1,
        })
        self.login("doctor")
        with patch("app.send_patient_report_email", return_value=(True, "Report email sent.")) as send_email:
            response = self.client.post(
                "/api/patients/PT-EMAIL/review",
                json={
                    "description": "Review completed",
                    "treatment": "Follow up",
                    "action": "approve",
                    "grade": 2,
                },
            )

        self.assertEqual(response.status_code, 200)
        sent_patient = send_email.call_args.args[0]
        self.assertEqual(sent_patient["doctorStatus"], "Reviewed")
        self.assertEqual(sent_patient["aiGrade"], 2)
        self.assertEqual(sent_patient["description"], "Review completed")
        self.assertTrue(response.get_json()["notification"]["emailSent"])

    def test_smtp_auth_failure_preserves_review_and_explains_configuration(self):
        self.patients.insert_one({
            "_id": "PT-EMAIL",
            "name": "Email Test",
            "email": "patient@example.com",
            "doctorStatus": "Pending",
            "aiGrade": 1,
        })
        self.login("doctor")
        auth_error = app.smtplib.SMTPAuthenticationError(
            535,
            b"5.7.8 Authentication failed",
        )
        with patch("app.send_patient_report_email", side_effect=auth_error):
            response = self.client.post(
                "/api/patients/PT-EMAIL/review",
                json={
                    "description": "Review completed",
                    "treatment": "Follow up",
                    "action": "approve",
                },
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.patients.find_one({"_id": "PT-EMAIL"})["doctorStatus"], "Reviewed")
        notification = response.get_json()["notification"]
        self.assertFalse(notification["emailSent"])
        self.assertIn("MAIL_USERNAME and MAIL_PASSWORD", notification["message"])

    def test_report_email_uses_configured_smtp_and_includes_review_details(self):
        mail_config = {
            "MAIL_SERVER": "smtp.example.test",
            "MAIL_PORT": "587",
            "MAIL_USE_TLS": "true",
            "MAIL_USERNAME": "smtp-user",
            "MAIL_PASSWORD": "smtp-password",
            "MAIL_DEFAULT_SENDER": "RetinaScan AI <reports@example.test>",
        }
        patient = {
            "_id": "PT-EMAIL",
            "name": "Email <Patient>",
            "age": 42,
            "gender": "Other",
            "phone": "+91 00000 00000",
            "email": "patient@example.test",
            "sugar": "100 mg/dL",
            "history": "Type 2 diabetes",
            "notes": "First screening",
            "date": "2026-11-28",
            "leftStatus": "Mild DR",
            "rightStatus": "Clear",
            "doctorStatus": "Reviewed",
            "doctor": "Test Doctor",
            "reviewedAt": "2026-11-28 22:00 UTC",
            "aiGrade": 2,
            "confidence": 81,
            "findings": ["Microaneurysms"],
            "rejectionReason": "Image quality is insufficient.",
            "description": "Review <completed>",
            "treatment": "Follow up",
        }
        with patch.dict(app.os.environ, mail_config), patch("app.smtplib.SMTP") as smtp_factory:
            smtp = smtp_factory.return_value.__enter__.return_value
            sent, detail = app.send_patient_report_email(patient)

        self.assertTrue(sent)
        self.assertEqual(detail, "Report email sent.")
        smtp_factory.assert_called_once_with("smtp.example.test", 587, timeout=15)
        smtp.starttls.assert_called_once()
        smtp.login.assert_called_once_with("smtp-user", "smtp-password")
        email_message = smtp.send_message.call_args.args[0]
        self.assertEqual(email_message["To"], "patient@example.test")
        plain_body = email_message.get_body(preferencelist=("plain",)).get_content()
        html_body = email_message.get_body(preferencelist=("html",)).get_content()
        self.assertIn("Assessment: Grade 2 - Moderate NPDR (Medium Risk)", plain_body)
        self.assertIn("Left eye status: Mild DR", plain_body)
        self.assertIn("Right eye status: Clear", plain_body)
        self.assertIn("Medical history: Type 2 diabetes", plain_body)
        self.assertIn("Reason for rejection: Image quality is insufficient.", plain_body)
        self.assertIn("Treatment or follow-up: Follow up", plain_body)
        self.assertIn("Email &lt;Patient&gt;", html_body)
        self.assertIn("Review &lt;completed&gt;", html_body)
        self.assertNotIn("Review <completed>", html_body)
        self.assertIn("Eye photos are not attached", html_body)
        self.assertEqual(list(email_message.iter_attachments()), [])

    def test_report_email_skips_missing_patient_address(self):
        with patch("app.smtplib.SMTP") as smtp_factory:
            sent, detail = app.send_patient_report_email({"name": "Email Test"})

        self.assertFalse(sent)
        self.assertIn("no email address", detail)
        smtp_factory.assert_not_called()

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
