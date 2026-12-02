let clinicPatients = [];
const validatedEyeFiles = { left: null, right: null };

function renderQuickHistory() {
  const list = document.getElementById('quick-history-list');
  list.innerHTML = clinicPatients.slice(0, 6).map(patient => `
    <div class="quick-history-item">
      <div class="qh-avatar">${escapeHtml(getInitials(patient.name))}</div>
      <div class="qh-info">
        <div class="qh-name">${escapeHtml(patient.name)}</div>
        <div class="qh-date">${escapeHtml(patient.id)} · ${formatDate(patient.date)}</div>
      </div>
      ${getStatusBadge(patient.doctorStatus)}
    </div>`).join('');
}

function renderHistoryTable(records) {
  document.getElementById('history-table-body').innerHTML = records.map(patient => {
    const grade = getGradeInfo(patient.aiGrade);
    return `<tr>
      <td><strong>${escapeHtml(patient.id)}</strong></td>
      <td>${escapeHtml(patient.name)}</td>
      <td>${formatDate(patient.date)}</td>
      <td>${getEyeStatusBadge(patient.leftStatus)}</td>
      <td>${getEyeStatusBadge(patient.rightStatus)}</td>
      <td>${patient.aiGrade === null
        ? 'Not screened'
        : `<span style="color:${grade.color};font-weight:600;">Grade ${patient.aiGrade} - ${grade.label}</span>`}</td>
      <td>${getStatusBadge(patient.doctorStatus)}</td>
      <td><button class="btn btn-sm btn-outline-primary" onclick="viewReport('${escapeHtml(patient.id)}')">View</button></td>
    </tr>`;
  }).join('');
}

async function filterHistory() {
  try {
    const search = document.getElementById('history-search').value.trim();
    const status = document.getElementById('history-filter').value;
    const params = new URLSearchParams();
    if (search) params.set('q', search);
    if (status) params.set('status', status);
    const result = await apiRequest(`/api/patients?${params}`);
    renderHistoryTable(result.patients);
  } catch (error) {
    showToast(error.message, 'error');
  }
}

function renderDoctors(records) {
  document.getElementById('doctors-grid').innerHTML = records.map(doctor => `
    <div class="doctor-card">
      <div class="doctor-avatar">${escapeHtml(doctor.avatar)}</div>
      <div class="doctor-name">${escapeHtml(doctor.name)}</div>
      <div class="doctor-spec">${escapeHtml(doctor.spec)}</div>
      <div class="doctor-status"><span class="status-dot ${escapeHtml(doctor.status)}"></span><span>${escapeHtml(doctor.status.charAt(0).toUpperCase() + doctor.status.slice(1))}</span></div>
      <div class="doctor-stats">${doctor.casesToday} cases reviewed today</div>
      ${doctor.currentCase ? `<div class="doctor-current">Reviewing ${escapeHtml(doctor.currentCase)}</div>` : '<div class="doctor-current" style="background:var(--bg-hover);color:var(--text-tertiary);">Available</div>'}
    </div>`).join('');
  document.getElementById('doctors-online').textContent = records.filter(doctor => doctor.status === 'online').length;
  document.getElementById('clinic-online-count').textContent = records.filter(doctor => doctor.status === 'online').length;
  document.getElementById('doctors-busy').textContent = records.filter(doctor => doctor.status === 'busy').length;
  document.getElementById('doctors-offline').textContent = records.filter(doctor => doctor.status === 'offline').length;
}

function renderReports() {
  const reviewed = clinicPatients.filter(patient => patient.doctorStatus === 'Reviewed');
  document.getElementById('reports-table-body').innerHTML = reviewed.map(patient => {
    const grade = getGradeInfo(patient.aiGrade);
    return `<tr>
      <td><strong>${escapeHtml(patient.id)}</strong></td>
      <td>${escapeHtml(patient.name)}</td>
      <td>${formatDate(patient.date)}</td>
      <td><span style="color:${grade.color};font-weight:600;">Grade ${patient.aiGrade} - ${grade.label}</span></td>
      <td>${escapeHtml(patient.doctor)}</td>
      <td class="text-sm text-muted" style="max-width:200px;">${escapeHtml((patient.description || '').substring(0, 60))}...</td>
      <td><button class="btn btn-sm btn-primary" onclick="viewReport('${escapeHtml(patient.id)}')">📄 Full Report</button></td>
    </tr>`;
  }).join('');
}

function viewReport(patientId) {
  const patient = clinicPatients.find(item => item.id === patientId);
  if (!patient) return;
  const hasScreening = patient.aiGrade !== null && patient.aiGrade !== undefined;
  const grade = hasScreening ? getGradeInfo(patient.aiGrade) : null;
  document.getElementById('modal-content').innerHTML = `
    <div class="patient-info-card mb-16">
      <div class="info-row"><span class="info-label">Patient</span><span class="info-value">${escapeHtml(patient.name)} (${escapeHtml(patient.id)})</span></div>
      <div class="info-row"><span class="info-label">Age / Gender</span><span class="info-value">${patient.age} / ${escapeHtml(patient.gender)}</span></div>
      <div class="info-row"><span class="info-label">Date of birth</span><span class="info-value">${formatDate(patient.dob)}</span></div>
      <div class="info-row"><span class="info-label">Date</span><span class="info-value">${formatDate(patient.date)}</span></div>
      <div class="info-row"><span class="info-label">Blood Sugar</span><span class="info-value">${escapeHtml(patient.sugar)}</span></div>
    </div>
    <div class="grid-2 mb-16"><div><strong>Left Eye:</strong> ${getEyeStatusBadge(patient.leftStatus)}</div><div><strong>Right Eye:</strong> ${getEyeStatusBadge(patient.rightStatus)}</div></div>
    ${hasScreening ? `<div class="grade-display mb-16">
      <div class="grade-circle grade-${patient.aiGrade}">${patient.aiGrade}</div>
      <div class="grade-info"><div class="grade-title">${grade.label}</div><div class="grade-desc">${grade.severity} · Reviewed by ${escapeHtml(patient.doctor)}</div></div>
    </div>` : '<p class="text-muted mb-16">This patient has not been screened yet.</p>'}
    ${patient.description ? `<div style="margin-bottom:16px;"><label class="form-label">Doctor's Diagnosis</label><p style="padding:12px;background:var(--bg-body);border-radius:var(--radius-sm);font-size:0.9rem;">${escapeHtml(patient.description)}</p></div>` : ''}
    ${patient.treatment ? `<div><label class="form-label">Suggested Treatment</label><p style="padding:12px;background:var(--success-bg);border-radius:var(--radius-sm);font-size:0.9rem;border:1px solid var(--success-light);">${escapeHtml(patient.treatment)}</p></div>` : '<p class="text-muted">Pending doctor review.</p>'}`;
  document.getElementById('report-modal').style.display = 'flex';
}

function closeModal() {
  document.getElementById('report-modal').style.display = 'none';
}

function resetImageCheck(eye) {
  const file = window.UPLOADED_FILES?.[`file-${eye}`];
  const button = document.getElementById(`check-${eye}-image`);
  const status = document.getElementById(`${eye}-image-check`);
  validatedEyeFiles[eye] = null;
  button.disabled = !file;
  button.textContent = file ? `Check ${eye} image` : `Upload ${eye} image first`;
  status.className = 'image-check-status';
  status.textContent = file ? `${file.name} needs checking.` : '';
}

function rejectEyeImage(eye, reason) {
  const input = document.getElementById(`file-${eye}`);
  const zone = document.getElementById(`upload-${eye}`);
  const button = document.getElementById(`check-${eye}-image`);
  const status = document.getElementById(`${eye}-image-check`);
  delete window.UPLOADED_FILES[`file-${eye}`];
  input.value = '';
  zone.classList.remove('has-image');
  zone.querySelector('.upload-preview')?.remove();
  zone.querySelector('.preview-text')?.remove();
  validatedEyeFiles[eye] = null;
  button.disabled = true;
  button.textContent = `Upload ${eye} image first`;
  status.className = 'image-check-status error';
  status.textContent = reason;
  showToast(reason, 'error');
}

async function checkEyeImage(eye) {
  const file = window.UPLOADED_FILES?.[`file-${eye}`];
  const button = document.getElementById(`check-${eye}-image`);
  const status = document.getElementById(`${eye}-image-check`);
  if (!file) {
    resetImageCheck(eye);
    return;
  }

  button.disabled = true;
  button.textContent = `Checking ${eye} image...`;
  status.className = 'image-check-status';
  status.textContent = 'Checking retinal appearance and focus...';
  const imageData = new FormData();
  imageData.append('image', file, file.name);
  try {
    const result = await apiRequest('/api/validate-image', {
      method: 'POST',
      body: imageData,
    });
    if (window.UPLOADED_FILES?.[`file-${eye}`] !== file) return;
    if (!result.valid) {
      rejectEyeImage(eye, result.reason);
      return;
    }
    validatedEyeFiles[eye] = file;
    status.className = 'image-check-status success';
    status.textContent = `✓ ${result.reason}`;
  } catch (error) {
    status.className = 'image-check-status error';
    status.textContent = error.message;
    showToast(error.message, 'error');
  } finally {
    if (window.UPLOADED_FILES?.[`file-${eye}`] !== file) {
      resetImageCheck(eye);
    } else {
      button.disabled = false;
      if (validatedEyeFiles[eye] === file) {
        button.textContent = `Check ${eye} image again`;
      } else {
        button.textContent = `Check ${eye} image`;
      }
    }
  }
}

function setupEyeImageCheck(eye) {
  const input = document.getElementById(`file-${eye}`);
  const zone = document.getElementById(`upload-${eye}`);
  const button = document.getElementById(`check-${eye}-image`);
  input.addEventListener('change', () => resetImageCheck(eye));
  zone.addEventListener('drop', () => resetImageCheck(eye));
  button.addEventListener('click', () => checkEyeImage(eye));
  resetImageCheck(eye);
}

async function handleSubmit(event) {
  event.preventDefault();
  const selectedImages = {
    left: window.UPLOADED_FILES?.['file-left'],
    right: window.UPLOADED_FILES?.['file-right'],
  };
  const left = selectedImages.left;
  const right = selectedImages.right;
  if (!left && !right) {
    showToast('Please upload at least one retinal image.', 'warning');
    return;
  }
  for (const [eye, file] of Object.entries(selectedImages)) {
    if (file && validatedEyeFiles[eye] !== file) {
      showToast(`Check the ${eye} image before submitting.`, 'warning');
      return;
    }
  }

  const form = event.target;
  const submitButton = form.querySelector('button[type="submit"]');
  submitButton.disabled = true;
  submitButton.textContent = 'Analyzing with EfficientNet-B6...';
  const formData = new FormData(form);
  if (left) formData.append('left', left);
  if (right) formData.append('right', right);

  try {
    const result = await apiRequest('/api/predict', { method: 'POST', body: formData });
    let message = `AI analysis complete — Patient ID: ${result.patientId}`;
    if (result.left) message += ` · Left: Grade ${result.left.grade} (${result.left.label})`;
    if (result.right) message += ` · Right: Grade ${result.right.grade} (${result.right.label})`;
    showToast(message, 'success');
    form.reset();
    window.UPLOADED_FILES = {};
    for (const eye of ['left', 'right']) {
      document.getElementById(`file-${eye}`).value = '';
      resetImageCheck(eye);
    }
    document.querySelectorAll('.upload-zone').forEach(zone => {
      zone.classList.remove('has-image');
      zone.querySelector('.upload-preview')?.remove();
      zone.querySelector('.preview-text')?.remove();
    });
    await loadClinicData();
  } catch (error) {
    showToast(error.message, 'error');
  } finally {
    submitButton.disabled = false;
    submitButton.textContent = '🚀 Submit for AI Analysis';
  }
}

async function loadClinicData() {
  const [patientResult, doctorResult] = await Promise.all([
    apiRequest('/api/patients'),
    apiRequest('/api/doctors'),
  ]);
  clinicPatients = patientResult.patients;
  renderQuickHistory();
  renderHistoryTable(clinicPatients);
  renderDoctors(doctorResult.doctors);
  renderReports();
}

async function initializeClinic() {
  const user = await checkAuth('clinic');
  if (!user) return;
  populateNavbar(user);
  setupUploadZone('upload-left', 'file-left');
  setupUploadZone('upload-right', 'file-right');
  setupEyeImageCheck('left');
  setupEyeImageCheck('right');
  setupCalculatedAgePreview('patient-dob', 'patient-age-preview');
  document.getElementById('patient-form').addEventListener('submit', handleSubmit);
  document.getElementById('report-modal').addEventListener('click', event => {
    if (event.target === event.currentTarget) closeModal();
  });
  await loadClinicData();
}

initializeClinic().catch(error => showToast(error.message, 'error'));
