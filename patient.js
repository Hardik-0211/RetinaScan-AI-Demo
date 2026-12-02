async function searchCase() {
  const query = document.getElementById('patient-search').value.trim().toUpperCase();
  document.getElementById('not-found').style.display = 'none';
  document.getElementById('search-results').style.display = 'none';
  if (!query) return;

  try {
    const { patient } = await apiRequest(`/api/patients/${encodeURIComponent(query)}`);
    const hasScreening = patient.aiGrade !== null && patient.aiGrade !== undefined;
    const grade = hasScreening ? getGradeInfo(patient.aiGrade) : null;
    document.getElementById('r-id').textContent = patient.id;
    document.getElementById('r-name').textContent = patient.name;
    document.getElementById('r-age').textContent = `${patient.age} / ${patient.gender}`;
    document.getElementById('r-dob').textContent = formatDate(patient.dob);
    document.getElementById('r-date').textContent = formatDate(patient.date);
    document.getElementById('r-doctor').textContent = patient.doctor;
    document.getElementById('r-left').innerHTML = getEyeStatusBadge(patient.leftStatus);
    document.getElementById('r-right').innerHTML = getEyeStatusBadge(patient.rightStatus);
    document.getElementById('r-grade').innerHTML = hasScreening
      ? `<span style="color:${grade.color};font-weight:700;">Grade ${patient.aiGrade} — ${grade.label}</span>`
      : 'Not screened';
    document.getElementById('r-sugar').textContent = patient.sugar;
    document.getElementById('result-status').innerHTML = getStatusBadge(patient.doctorStatus);

    const reviewed = hasScreening && patient.doctorStatus === 'Reviewed';
    document.getElementById('status-timeline').innerHTML = hasScreening ? `
      <div class="timeline-step completed"><div class="step-circle">✓</div><div class="step-label">Images Uploaded</div></div>
      <div class="timeline-connector completed"></div>
      <div class="timeline-step completed"><div class="step-circle">✓</div><div class="step-label">AI Analysis Done</div></div>
      <div class="timeline-connector ${reviewed ? 'completed' : ''}"></div>
      <div class="timeline-step ${reviewed ? 'completed' : 'active'}"><div class="step-circle">${reviewed ? '✓' : '⏳'}</div><div class="step-label">Doctor Review</div></div>
      <div class="timeline-connector ${reviewed ? 'completed' : ''}"></div>
      <div class="timeline-step ${reviewed ? 'completed' : ''}"><div class="step-circle">${reviewed ? '✓' : '○'}</div><div class="step-label">Report Ready</div></div>`
      : '<div class="timeline-step completed"><div class="step-circle">✓</div><div class="step-label">Account Created</div></div><div class="timeline-connector"></div><div class="timeline-step active"><div class="step-circle">○</div><div class="step-label">Screening Not Started</div></div>';

    const reportCard = document.getElementById('doctor-report-card');
    if (reviewed && patient.description) {
      reportCard.style.display = 'block';
      document.getElementById('r-description').textContent = patient.description;
      document.getElementById('r-treatment').textContent = patient.treatment;
    } else {
      reportCard.style.display = 'none';
    }
    document.getElementById('search-results').style.display = 'block';
  } catch (error) {
    if (error.message === 'Patient record not found') {
      document.getElementById('not-found').style.display = 'block';
    } else {
      showToast(error.message, 'error');
    }
  }
}

(async () => {
  const user = await checkAuth('patient');
  if (user) {
    populateNavbar(user);
    document.getElementById('patient-search').value = user.id;
    document.getElementById('patient-search').addEventListener('keydown', event => {
      if (event.key === 'Enter') searchCase();
    });
  }
})().catch(error => showToast(error.message, 'error'));
