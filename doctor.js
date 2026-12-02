let currentReviewPatient = null;
let reviewAction = 'approve';
let heatmapOn = false;
let pendingPatients = [];
let reviewedPatients = [];

const reviewSuggestions = [
  {
    label: 'Clear (No DR)',
    severity: 'Normal',
    description: 'No signs of diabetic retinopathy detected in the retinal image. The retina appears healthy, with no visible abnormalities associated with diabetic damage.',
    treatment: [
      '- No specific retinal treatment required.',
      '- Maintain proper blood sugar and blood pressure levels.',
      '- Schedule routine annual retinal examinations.',
    ].join('\n'),
  },
  {
    label: 'Mild NPDR',
    severity: 'Mild',
    description: 'Mild non-proliferative diabetic retinopathy detected. Small microaneurysms may be present in the retinal blood vessels. No advanced retinal damage is observed.',
    treatment: [
      '- Maintain controlled blood glucose and blood pressure.',
      '- Follow a healthy diet and regular exercise routine.',
      '- Schedule a dilated eye examination, generally within 6–12 months as advised by an ophthalmologist.',
    ].join('\n'),
  },
  {
    label: 'Moderate NPDR',
    severity: 'Moderate',
    description: 'Moderate non-proliferative diabetic retinopathy detected. The retinal image may show multiple microaneurysms, small hemorrhages, and other vascular abnormalities.',
    treatment: [
      '- Improve blood sugar, blood pressure, and cholesterol control.',
      '- Schedule a comprehensive retinal examination with an ophthalmologist.',
      '- Follow-up generally within 3–6 months, depending on clinical findings.',
      '- Monitor for progression of retinal damage.',
    ].join('\n'),
  },
  {
    label: 'Severe NPDR',
    severity: 'Severe',
    description: 'Severe non-proliferative diabetic retinopathy detected. Significant retinal vascular abnormalities and multiple hemorrhages may be present. There is an increased risk of progression to proliferative diabetic retinopathy.',
    treatment: [
      '- Prompt evaluation by a retina specialist is recommended.',
      '- Closely monitor retinal changes.',
      '- Consider additional investigations such as OCT or retinal imaging.',
      '- Treatment may be required depending on progression and clinical findings.',
    ].join('\n'),
  },
  {
    label: 'Proliferative DR',
    severity: 'Critical',
    description: 'Proliferative diabetic retinopathy detected. Abnormal new blood vessel growth (neovascularization) may be present. This condition carries a significant risk of retinal bleeding, retinal detachment, and severe vision loss.',
    treatment: [
      '- Urgent consultation with a retina specialist is required.',
      '- Panretinal photocoagulation (laser treatment) may be recommended.',
      '- Anti-VEGF injections may be considered.',
      '- Vitrectomy may be required in cases of significant vitreous hemorrhage or tractional retinal detachment.',
      '- Regular specialist follow-up is essential.',
    ].join('\n'),
  },
];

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

function updateHeatmapButton() {
  const button = document.getElementById('heatmap-btn');
  button.textContent = heatmapOn ? '🖼️ Show Original' : '🌡️ Toggle AI Heatmap';
  button.classList.toggle('btn-primary', heatmapOn);
  button.classList.toggle('btn-outline', !heatmapOn);
}

function updateReviewImages() {
  if (!currentReviewPatient) return;

  const scanId = currentReviewPatient.scanId;
  const images = [
    { eye: 'left', element: document.getElementById('review-left-img'), fallback: 'assets/retina_left.jpg' },
    { eye: 'right', element: document.getElementById('review-right-img'), fallback: 'assets/retina_right.jpg' },
  ];

  images.forEach(({ eye, element, fallback }) => {
    const status = currentReviewPatient[`${eye}Status`];
    const hasUploadedImage = scanId && status !== 'Not uploaded' && status !== 'Not screened';
    if (!hasUploadedImage) {
      element.onerror = null;
      element.src = fallback;
      return;
    }

    element.onerror = () => {
      if (heatmapOn) {
        heatmapOn = false;
        updateHeatmapButton();
        updateReviewImages();
        showToast('Could not generate the heatmap for this image.', 'warning');
      } else {
        element.onerror = null;
        element.src = fallback;
      }
    };
    const heatmapQuery = heatmapOn ? '?heatmap=true' : '';
    element.src = `/api/scans/${encodeURIComponent(scanId)}/images/${eye}${heatmapQuery}`;
  });
}

function selectedReviewGrade() {
  const override = document.getElementById('severity-override').value;
  const grade = override === '' ? currentReviewPatient?.aiGrade : Number(override);
  return Number.isInteger(grade) && grade >= 0 && grade < reviewSuggestions.length ? grade : null;
}

function updateReviewSuggestion() {
  const grade = selectedReviewGrade();
  const card = document.getElementById('review-suggestion-card');
  if (grade === null) {
    card.hidden = true;
    return;
  }

  const suggestion = reviewSuggestions[grade];
  const gradeSource = document.getElementById('severity-override').value === ''
    ? 'AI grade'
    : 'doctor-selected grade';
  document.getElementById('review-suggestion-grade').textContent =
    `Level ${grade} - ${suggestion.label} (${suggestion.severity}; ${gradeSource})`;
  document.getElementById('review-suggestion-description').textContent = suggestion.description;
  document.getElementById('review-suggestion-treatment').textContent = suggestion.treatment;
  card.hidden = false;
}

function applyReviewSuggestions() {
  const grade = selectedReviewGrade();
  if (grade === null) return;
  document.getElementById('doctor-notes').value = reviewSuggestions[grade].description;
  document.getElementById('doctor-treatment').value = reviewSuggestions[grade].treatment;
}

function clearReviewSuggestions() {
  document.getElementById('doctor-notes').value = '';
  document.getElementById('doctor-treatment').value = '';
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
  heatmapOn = false;
  updateHeatmapButton();
  const grade = getGradeInfo(patient.aiGrade);
  document.getElementById('review-patient-id').textContent = patient.id;
  document.getElementById('rp-name').textContent = patient.name;
  document.getElementById('rp-age').textContent = `${patient.age} / ${patient.gender}`;
  document.getElementById('rp-dob').textContent = formatDate(patient.dob);
  document.getElementById('rp-id').textContent = patient.id;
  document.getElementById('rp-sugar').textContent = patient.sugar;
  document.getElementById('rp-sugar-condition').textContent = patient.sugarAssessment?.condition || 'Not classified';
  document.getElementById('rp-sugar-severity').textContent = patient.sugarAssessment?.severity || 'No numeric reading';
  document.getElementById('rp-history').textContent = patient.history;
  document.getElementById('review-grade-circle').textContent = patient.aiGrade;
  document.getElementById('review-grade-circle').className = `grade-circle grade-${patient.aiGrade}`;
  document.getElementById('review-grade-title').textContent = grade.label;
  const confidence = patient.confidence > 0 ? `Demo estimate: ${patient.confidence}%` : 'Not available';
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
  document.getElementById('rejection-reason').value = '';
  handleReviewAction('approve');
  updateReviewSuggestion();

  updateReviewImages();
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
  if (!currentReviewPatient?.scanId) {
    showToast('No uploaded scan is available to generate a heatmap.', 'warning');
    return;
  }
  heatmapOn = !heatmapOn;
  updateHeatmapButton();
  updateReviewImages();
}

function handleReviewAction(action) {
  reviewAction = action;
  document.getElementById('rejection-reason-group').style.display = action === 'reject' ? 'block' : 'none';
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
  const rejectionReason = document.getElementById('rejection-reason').value;
  if (reviewAction === 'reject' && !rejectionReason) {
    showToast('Please select a reason for rejecting this case.', 'warning');
    return;
  }
  const payload = {
    description,
    treatment: document.getElementById('doctor-treatment').value.trim(),
    action: reviewAction,
  };
  if (reviewAction === 'reject') payload.rejectionReason = rejectionReason;
  const grade = document.getElementById('severity-override').value;
  if (grade !== '') payload.grade = Number(grade);
  try {
    const result = await apiRequest(`/api/patients/${encodeURIComponent(currentReviewPatient.id)}/review`, {
      method: 'POST',
      body: JSON.stringify(payload),
    });
    const notification = result.notification;
    const notificationMessage = notification?.message ? ` ${notification.message}` : '';
    showToast(
      `${reviewAction === 'approve' ? 'Review' : 'Rejection'} for ${result.patient.name} submitted.${notificationMessage}`,
      notification?.emailSent === false ? 'warning' : 'success',
    );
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
