let currentReviewPatient = null;
let reviewAction = 'approve';
let heatmapOn = false;
let pendingPatients = [];
let reviewedPatients = [];

function renderQueueItem(patient, index) {
  const grade = getGradeInfo(patient.aiGrade);
  return `<div class="queue-item ${currentReviewPatient?.id === patient.id ? 'active-review' : ''}">
    <div class="queue-number">${index + 1}</div>
    <div class="queue-info">
      <div class="queue-name">${escapeHtml(patient.name)} <span class="text-muted text-sm">(${escapeHtml(patient.id)})</span></div>
      <div class="queue-meta">${getEyeStatusBadge(patient.leftStatus)} ${getEyeStatusBadge(patient.rightStatus)} · <span style="color:${grade.color};font-weight:600;">Grade ${patient.aiGrade}</span> · ${formatDate(patient.date)}</div>
    </div>
    ${getPriorityBadge(patient.priority)}
    <div class="queue-action"><button class="btn btn-sm btn-primary" onclick="loadCase('${escapeHtml(patient.id)}')">🔬 Review</button></div>
  </div>`;
}

function renderQueues() {
  const urgent = pendingPatients.filter(patient => patient.priority <= 2);
  document.getElementById('urgent-queue-preview').innerHTML = urgent.length
    ? urgent.map(renderQueueItem).join('')
    : '<div class="empty-state" style="padding:20px;"><p>No urgent cases at the moment.</p></div>';
  document.getElementById('full-queue').innerHTML = pendingPatients.length
    ? pendingPatients.map(renderQueueItem).join('')
    : '<div class="empty-state"><div class="empty-icon">✅</div><h3>All Caught Up!</h3><p>No pending cases to review.</p></div>';
  document.getElementById('stat-pending').textContent = pendingPatients.length;
  document.getElementById('stat-urgent').textContent = urgent.length;
  document.getElementById('queue-count').textContent = pendingPatients.length;
}

function renderDocHistory() {
  document.getElementById('doc-history-body').innerHTML = reviewedPatients.map(patient => {
    const grade = getGradeInfo(patient.aiGrade);
    return `<tr>
      <td><strong>${escapeHtml(patient.id)}</strong></td>
      <td>${escapeHtml(patient.name)}</td>
      <td>${formatDate(patient.date)}</td>
      <td><span style="color:${grade.color};font-weight:600;">Grade ${patient.aiGrade} - ${grade.label}</span></td>
      <td>${getStatusBadge(patient.doctorStatus)}</td>
      <td class="text-sm" style="max-width:250px;">${escapeHtml(patient.treatment || 'N/A')}</td>
    </tr>`;
  }).join('');
}

async function loadDoctorData() {
  const [pending, reviewed, rejected, dashboard, profile] = await Promise.all([
    apiRequest('/api/patients?status=Pending'),
    apiRequest('/api/patients?status=Reviewed'),
    apiRequest('/api/patients?status=Rejected'),
    apiRequest('/api/dashboard'),
    apiRequest('/api/doctors/me'),
  ]);
  pendingPatients = pending.patients.sort((a, b) => a.priority - b.priority);
  reviewedPatients = [...reviewed.patients, ...rejected.patients];
  renderQueues();
  renderDocHistory();
  document.getElementById('stat-reviewed-today').textContent = dashboard.reviewedCases;
  document.getElementById('stat-total-reviews').textContent = dashboard.reviewedCases;
  const isOnline = profile.doctor.status === 'online';
  document.getElementById('online-toggle').classList.toggle('active', isOnline);
  document.getElementById('online-label').textContent = isOnline ? 'Online' : 'Offline';
  document.getElementById('online-label').style.color = isOnline ? 'var(--success)' : 'var(--text-tertiary)';
}

function loadCase(patientId) {
  const patient = pendingPatients.find(item => item.id === patientId);
  if (!patient) return;
  currentReviewPatient = patient;
  reviewAction = 'approve';
  const grade = getGradeInfo(patient.aiGrade);
  document.getElementById('review-patient-id').textContent = patient.id;
  document.getElementById('rp-name').textContent = patient.name;
  document.getElementById('rp-age').textContent = `${patient.age} / ${patient.gender}`;
  document.getElementById('rp-id').textContent = patient.id;
  document.getElementById('rp-sugar').textContent = patient.sugar;
  document.getElementById('rp-history').textContent = patient.history;
  document.getElementById('review-grade-circle').textContent = patient.aiGrade;
  document.getElementById('review-grade-circle').className = `grade-circle grade-${patient.aiGrade}`;
  document.getElementById('review-grade-title').textContent = grade.label;
  const confidence = patient.confidence > 0 ? `Demo only: ${patient.confidence}%` : 'Not available';
  document.getElementById('review-grade-desc').textContent = `${grade.severity} · ${confidence}`;
  document.getElementById('review-confidence').textContent = confidence;
  document.getElementById('review-confidence-bar').style.width = patient.confidence > 0 ? `${patient.confidence}%` : '0%';
  document.getElementById('review-findings').innerHTML = (patient.findings || []).length
    ? patient.findings.map(finding => `<li><span class="finding-icon"></span>${escapeHtml(finding)}</li>`).join('')
    : '<li>No finding summary available.</li>';
  document.getElementById('review-content').style.display = 'grid';
  document.getElementById('no-case-selected').style.display = 'none';
  document.getElementById('doctor-notes').value = '';
  document.getElementById('doctor-treatment').value = '';
  document.getElementById('severity-override').value = '';
  handleReviewAction('approve');

  const leftImage = document.getElementById('review-left-img');
  const rightImage = document.getElementById('review-right-img');
  leftImage.onerror = () => { leftImage.src = 'assets/retina_left.jpg'; };
  rightImage.onerror = () => { rightImage.src = 'assets/retina_right.jpg'; };
  leftImage.src = patient.scanId
    ? `/api/scans/${encodeURIComponent(patient.scanId)}/images/left`
    : 'assets/retina_left.jpg';
  rightImage.src = patient.scanId
    ? `/api/scans/${encodeURIComponent(patient.scanId)}/images/right`
    : 'assets/retina_right.jpg';
  switchSection('sec-review');
  renderQueues();
}

function toggleOnline() {
  const toggle = document.getElementById('online-toggle');
  const nextStatus = toggle.classList.contains('active') ? 'offline' : 'online';
  apiRequest('/api/doctors/me/status', {
    method: 'PATCH',
    body: JSON.stringify({ status: nextStatus }),
  }).then(result => {
    toggle.classList.toggle('active', result.status === 'online');
    const label = document.getElementById('online-label');
    label.textContent = result.status === 'online' ? 'Online' : 'Offline';
    label.style.color = result.status === 'online' ? 'var(--success)' : 'var(--text-tertiary)';
  }).catch(error => showToast(error.message, 'error'));
}

function toggleHeatmap() {
  heatmapOn = !heatmapOn;
  const button = document.getElementById('heatmap-btn');
  document.getElementById('review-left-img').src = heatmapOn ? 'assets/retina_heatmap.jpg' : (
    currentReviewPatient?.scanId
      ? `/api/scans/${encodeURIComponent(currentReviewPatient.scanId)}/images/left`
      : 'assets/retina_left.jpg'
  );
  button.textContent = heatmapOn ? '🖼️ Show Original' : '🌡️ Toggle AI Heatmap';
  button.classList.toggle('btn-primary', heatmapOn);
  button.classList.toggle('btn-outline', !heatmapOn);
}

function handleReviewAction(action) {
  reviewAction = action;
  const approve = document.getElementById('btn-approve');
  const reject = document.getElementById('btn-reject');
  approve.style.boxShadow = action === 'approve' ? '0 0 0 3px var(--success-light)' : 'none';
  reject.style.boxShadow = action === 'reject' ? '0 0 0 3px var(--danger-light)' : 'none';
  approve.style.opacity = action === 'reject' ? '0.5' : '';
  reject.style.opacity = action === 'approve' ? '0.5' : '';
}

async function submitReview() {
  if (!currentReviewPatient) {
    showToast('No case selected for review.', 'error');
    return;
  }
  const description = document.getElementById('doctor-notes').value.trim();
  if (!description) {
    showToast('Please add your description/notes before submitting.', 'warning');
    return;
  }
  const payload = {
    description,
    treatment: document.getElementById('doctor-treatment').value.trim(),
    action: reviewAction,
  };
  const grade = document.getElementById('severity-override').value;
  if (grade !== '') payload.grade = Number(grade);
  try {
    const result = await apiRequest(`/api/patients/${encodeURIComponent(currentReviewPatient.id)}/review`, {
      method: 'POST',
      body: JSON.stringify(payload),
    });
    showToast(`${reviewAction === 'approve' ? 'Review' : 'Rejection'} for ${result.patient.name} submitted.`, 'success');
    currentReviewPatient = null;
    await loadDoctorData();
    const next = pendingPatients[0];
    if (next) loadCase(next.id);
    else {
      document.getElementById('review-content').style.display = 'none';
      document.getElementById('no-case-selected').style.display = 'block';
    }
  } catch (error) {
    showToast(error.message, 'error');
  }
}

(async () => {
  const user = await checkAuth('doctor');
  if (!user) return;
  populateNavbar(user);
  await loadDoctorData();
  if (pendingPatients.length) loadCase(pendingPatients[0].id);
  else {
    document.getElementById('review-content').style.display = 'none';
    document.getElementById('no-case-selected').style.display = 'block';
  }
})().catch(error => showToast(error.message, 'error'));
