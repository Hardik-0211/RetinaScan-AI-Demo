# RetinaScan AI

RetinaScan AI is a Flask application for diabetic-retinopathy image screening. Python owns authentication, signed Flask session cookies, role authorization, patient/doctor/clinic records, reviews, dashboard metrics, image inference, and MongoDB storage. HTML, CSS, and JavaScript provide the browser interface and call the Flask API.

## Run locally

1. Start MongoDB locally.
2. Copy `.env.example` to `.env`; set a unique `SECRET_KEY` and a strong bootstrap admin password. The local `.env` is excluded from Git.
3. Install dependencies and start Flask:

```powershell
python -m pip install -r requirements.txt
python app.py
```

Open `http://127.0.0.1:5000`. The app creates or updates only the configured admin account from `BOOTSTRAP_ADMIN_USERNAME` and `BOOTSTRAP_ADMIN_PASSWORD`; passwords are stored as Werkzeug hashes. No patient, doctor, clinic, or demo login records are seeded. Old demo credential variables are ignored.

There is no public signup page or signup API. While signed in as admin, open **User Accounts** in the admin sidebar to create patient, doctor, or clinic accounts and their MongoDB profiles. Patients start as “Not screened.” Passwords must be at least 8 characters. The CLI option `python app.py create-user` is also available for manually linking an account to an existing profile ID. Screenings, doctor reviews, and activity are stored in MongoDB; uploaded images use MongoDB GridFS and are also copied to the private, non-served `uploads/` folder. Scan metadata in the `scans` collection associates each local copy with its patient and eye. Keep `uploads/` access restricted and out of source control because it contains health images. Each JPEG, PNG, or WebP image is limited to 10 MB.

After a doctor reviews a case, the app emails the patient a styled HTML report with a plain-text alternative. It includes patient details, medical history and notes, screening findings and eye status, and the doctor's assessment and treatment or follow-up information; eye photos are not attached. Configure `MAIL_SERVER`, `MAIL_PORT`, `MAIL_USE_TLS`, and `MAIL_DEFAULT_SENDER` in `.env`; set `MAIL_USERNAME` and `MAIL_PASSWORD` when the SMTP server requires authentication. The review remains saved if email delivery fails, and the doctor is notified in the app.

On the doctor review screen, draft notes and treatment suggestions follow the AI grade or selected severity override. Doctors can apply or clear the draft fields and edit them; the suggestions are not a diagnosis. Rejections require a reason, which is saved with the review and included in the patient report.

Patient forms collect date of birth instead of manually entered age. The browser previews age, and the server calculates and stores the authoritative age; existing profiles that only have an age remain supported. The doctor view classifies fasting blood-sugar readings in mg/dL: below 70 is hypoglycemia, 70–99 normal, 100–125 prediabetes, 126–199 high, 200–299 very high, and 300 or above extremely high / urgent attention. These demo categories are not a diagnosis.

## API

- `POST /api/login`, `GET /api/session`, `POST /api/logout` — MongoDB-backed login and signed session cookie.
- `GET /api/patients`, `GET /api/patients/<patient_id>` — role-authorized patient records and search.
- `GET /api/doctors`, `GET /api/clinics`, `GET /api/dashboard` — dashboard data.
- `PATCH /api/doctors/me/status`, `POST /api/patients/<patient_id>/review` — doctor presence and review actions.
- `GET /api/scans/<scan_id>/images/<eye>?heatmap=true` — generated Grad-CAM visualization for an uploaded scan eye.
- `POST /api/validate-image` — clinic-only local retinal appearance and focus check for one eye image.
- `POST /api/predict` — clinic retinal-image prediction and persistence.
- `GET /api/health` — model and MongoDB status.

## Model

The PyTorch weights are expected at `model/DR_effinetB6_best.pth`. The weights are available from the [RetinaScan EfficientNet-B6 Kaggle model](https://www.kaggle.com/models/abhiafk/retinascan-dr-efficientnet-b6). The `/api/predict` endpoint accepts `left` and `right` image fields plus patient details, and returns grades 0-4, labels, severity, and the raw regression value. The doctor screen also shows a demo confidence estimate based on distance from the nearest grade threshold (50 at a boundary, increasing farther inside a grade range); this is not a calibrated probability.

The doctor review page can generate a Grad-CAM overlay for each uploaded eye. It weights activations from the model's final feature layer using gradients of the raw regression score, then overlays the normalized map on the same square crop used for inference. This shows regions that influenced the model score; it is not lesion segmentation, a clinical diagnosis, or a clinically validated explanation.

The clinic upload page provides a separate **Check image** action for each selected eye. Checks run locally against the fundus-style feature ranges of `.jpg`, `.jpeg`, `.png`, and `.webp` examples in the `Images/` folder; additions and replacements are detected on the next check without restarting Flask. An image must pass before submission, and `/api/predict` repeats the check before inference or storage. Keep `Images/` alongside `app.py` when deploying. This lightweight reference heuristic can reject obvious blur and non-fundus images, but it is not a trained or clinically validated image-quality classifier.

The current 28-image `Images/` set matches CHASE_DB1, which provides vessel-segmentation annotations rather than diabetic-retinopathy severity grades. It is suitable as a fundus-image reference, not as ground-truth validation for grades 0-4.

## Tests

Run the API and MongoDB integration tests with:

```powershell
python -m unittest discover -s tests
```
