# RetinaScan AI Demo

RetinaScan AI is a Flask application for diabetic-retinopathy image screening. Python owns authentication, signed Flask session cookies, role authorization, patient/doctor/clinic records, reviews, dashboard metrics, image inference, and MongoDB storage. HTML, CSS, and JavaScript provide the browser interface and call the Flask API.

## Run locally

1. Start MongoDB locally.
2. Copy `.env.example` to `.env` and set a unique `SECRET_KEY`. The repository's local `.env` uses demo credentials and is excluded from Git.
3. Install dependencies and start Flask:

```powershell
python -m pip install -r requirements.txt
python app.py
```

Open `http://127.0.0.1:5000`. The demo login is pre-filled; choose a role and sign in with the `DEMO_EMAIL` and `DEMO_PASSWORD` configured in `.env`.

The app seeds the demo patient, doctor, clinic, and activity records into MongoDB on first startup. New screenings, doctor reviews, and activity records are persisted. Uploaded images and scan metadata are stored in MongoDB GridFS and the `scans` collection. Each JPEG, PNG, or WebP image is limited to 10 MB.

## API

- `POST /api/login`, `GET /api/session`, `POST /api/logout` — demo login and signed session cookie.
- `GET /api/patients`, `GET /api/patients/<patient_id>` — role-authorized patient records and search.
- `GET /api/doctors`, `GET /api/clinics`, `GET /api/dashboard` — dashboard data.
- `PATCH /api/doctors/me/status`, `POST /api/patients/<patient_id>/review` — doctor presence and review actions.
- `POST /api/predict` — clinic retinal-image prediction and persistence.
- `GET /api/health` — model and MongoDB status.

## Model

The PyTorch weights are expected at `model/DR_effinetB6_best.pth`. The weights are available from the [RetinaScan EfficientNet-B6 Kaggle model](https://www.kaggle.com/models/abhiafk/retinascan-dr-efficientnet-b6). The `/api/predict` endpoint accepts `left` and `right` image fields plus patient details, and returns grades 0-4, labels, severity, and the raw regression value.

## Tests

Run the API and MongoDB integration tests with:

```powershell
python -m unittest discover -s tests
```
