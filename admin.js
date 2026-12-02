function renderBarChart(containerId, records) {
  const maximum = Math.max(1, ...records.map(item => item.value));
  document.getElementById(containerId).innerHTML = records.map(item => `
    <div class="bar" style="height:${(item.value / maximum) * 80}%;">
      <span class="bar-value">${item.value}</span>
      <span class="bar-label">${escapeHtml(item.label)}</span>
    </div>`).join('');
}

function renderPending(records) {
  const pending = records.filter(patient => patient.doctorStatus === 'Pending')
    .sort((a, b) => a.priority - b.priority);
  document.getElementById('admin-pending-body').innerHTML = pending.map(patient => `
    <tr>
      <td><strong>${escapeHtml(patient.id)}</strong></td>
      <td>${escapeHtml(patient.name)}</td>
      <td>${formatDate(patient.date)}</td>
      <td>${getPriorityBadge(patient.priority)}</td>
    </tr>`).join('');
}

async function renderAdminPatients() {
  try {
    const query = document.getElementById('admin-patient-search').value.trim();
    const params = new URLSearchParams();
    if (query) params.set('q', query);
    const result = await apiRequest(`/api/patients?${params}`);
    const records = result.patients;
    document.getElementById('admin-patients-body').innerHTML = records.map(patient => {
      const grade = getGradeInfo(patient.aiGrade);
      return `<tr>
        <td><strong>${escapeHtml(patient.id)}</strong></td>
        <td>${escapeHtml(patient.name)}</td>
        <td>${patient.age}</td>
        <td>${escapeHtml(patient.gender)}</td>
        <td>${formatDate(patient.date)}</td>
        <td>${patient.aiGrade === null
          ? 'Not screened'
          : `<span style="color:${grade.color};font-weight:600;">Grade ${patient.aiGrade} - ${grade.label}</span>`}</td>
        <td>${getStatusBadge(patient.doctorStatus)}</td>
        <td>${escapeHtml(patient.doctor)}</td>
      </tr>`;
    }).join('');
  } catch (error) {
    showToast(error.message, 'error');
  }
}

function renderAdminDoctors(records) {
  document.getElementById('admin-doctors-grid').innerHTML = records.map(doctor => `
    <div class="doctor-card">
      <div class="doctor-avatar">${escapeHtml(doctor.avatar)}</div>
      <div class="doctor-name">${escapeHtml(doctor.name)}</div>
      <div class="doctor-spec">${escapeHtml(doctor.spec)}</div>
      <div class="doctor-status"><span class="status-dot ${escapeHtml(doctor.status)}"></span><span>${escapeHtml(doctor.status.charAt(0).toUpperCase() + doctor.status.slice(1))}</span></div>
      <div class="doctor-stats">${doctor.casesToday} cases today</div>
    </div>`).join('');
}

function renderAdminClinics(records) {
  document.getElementById('admin-clinics-grid').innerHTML = records.map(clinic => `
    <div class="card">
      <div class="card-body" style="text-align:center;">
        <div style="font-size:2.5rem;margin-bottom:10px;">🏥</div>
        <h3>${escapeHtml(clinic.name)}</h3>
        <p class="text-muted text-sm">${escapeHtml(clinic.id)}</p>
        <div style="margin:12px 0;"><span class="badge ${clinic.active ? 'badge-success' : 'badge-neutral'}">${clinic.active ? 'Active' : 'Inactive'}</span></div>
        <div class="stat-value" style="font-size:1.3rem;">${clinic.totalScans}</div>
        <div class="text-sm text-muted">Total Screenings</div>
      </div>
    </div>`).join('');
}

function renderAdminUsers(records) {
  const body = document.getElementById('admin-users-body');
  body.innerHTML = records.length ? records.map(account => `
    <tr>
      <td>${escapeHtml(account.name)}</td>
      <td>${escapeHtml(account.username)}</td>
      <td>${escapeHtml(account.role.charAt(0).toUpperCase() + account.role.slice(1))}</td>
      <td><strong>${escapeHtml(account.recordId)}</strong></td>
      <td><span class="badge ${account.active ? 'badge-success' : 'badge-neutral'}">${account.active ? 'Active' : 'Disabled'}</span></td>
    </tr>`).join('') : '<tr><td colspan="5" class="text-center text-muted">No user accounts found.</td></tr>';
}

function updateAccountFields() {
  const role = document.getElementById('new-user-role').value;
  const patientFields = document.getElementById('new-user-patient-fields');
  const doctorFields = document.getElementById('new-user-doctor-fields');
  patientFields.hidden = role !== 'patient';
  doctorFields.hidden = role !== 'doctor';
  document.querySelectorAll('[data-role-required]').forEach(field => {
    field.required = field.closest(`#new-user-${role}-fields`) !== null;
  });
}

async function createAdminUser(event) {
  event.preventDefault();
  const form = event.currentTarget;
  const button = document.getElementById('create-user-button');
  button.disabled = true;
  try {
    const result = await apiRequest('/api/admin/users', {
      method: 'POST',
      body: JSON.stringify(Object.fromEntries(new FormData(form).entries())),
    });
    showToast(
      `Created ${result.user.role} account. Profile ID: ${result.user.recordId}`,
      'success',
    );
    form.reset();
    updateAccountFields();
    const usersResult = await apiRequest('/api/admin/users');
    renderAdminUsers(usersResult.users);
  } catch (error) {
    showToast(error.message, 'error');
  } finally {
    button.disabled = false;
  }
}

function renderActivity(records) {
  document.getElementById('admin-activity-body').innerHTML = records.map(item => `
    <tr>
      <td>${escapeHtml(item.timestamp)}</td>
      <td>${escapeHtml(item.user)}</td>
      <td>${escapeHtml(item.role)}</td>
      <td>${escapeHtml(item.action)}</td>
      <td>${escapeHtml(item.details)}</td>
    </tr>`).join('');
  document.getElementById('admin-recent-activity-body').innerHTML = records.slice(0, 5).map(item => `
    <tr><td class="text-sm">${escapeHtml(item.timestamp)}</td><td>${escapeHtml(item.user)}</td><td>${escapeHtml(item.details)}</td></tr>
  `).join('');
}

function renderGradeChart(counts) {
  const colors = ['#059669', '#34d399', '#d97706', '#f97316', '#dc2626'];
  const total = counts.reduce((sum, value) => sum + value, 0);
  let start = 0;
  const segments = counts.map((count, index) => {
    const end = start + (total ? count / total * 100 : 0);
    const segment = `${colors[index]} ${start}% ${end}%`;
    start = end;
    return segment;
  });
  document.getElementById('grade-chart').style.background = `conic-gradient(${segments.join(',')})`;
  document.getElementById('grade-chart-total').textContent = total;
  document.getElementById('grade-chart-legend').innerHTML = counts.map((count, index) => {
    const grade = getGradeInfo(index);
    const percentage = total ? Math.round(count / total * 100) : 0;
    return `<div class="legend-item"><span class="legend-dot" style="background:${colors[index]}"></span>${grade.label} (${percentage}%)</div>`;
  }).join('');
}

async function initializeAdmin() {
  const user = await checkAuth('admin');
  if (!user) return;
  populateNavbar(user);
  setupCalculatedAgePreview('new-patient-dob', 'new-patient-age-preview');
  document.getElementById('admin-user-form').addEventListener('submit', createAdminUser);
  document.getElementById('new-user-role').addEventListener('change', updateAccountFields);
  updateAccountFields();
  const [dashboard, patientResult, doctorResult, clinicResult, usersResult] = await Promise.all([
    apiRequest('/api/dashboard'),
    apiRequest('/api/patients'),
    apiRequest('/api/doctors'),
    apiRequest('/api/clinics'),
    apiRequest('/api/admin/users'),
  ]);
  document.getElementById('admin-total-patients').textContent = dashboard.totalPatients;
  document.getElementById('admin-active-clinics').textContent = dashboard.activeClinics;
  document.getElementById('admin-online-docs').textContent = dashboard.onlineDoctors;
  document.getElementById('admin-cases-today').textContent = dashboard.casesToday;
  document.getElementById('admin-approval-rate').textContent = `${dashboard.approvalRate}%`;
  document.getElementById('admin-review-time').textContent = '—';
  document.getElementById('admin-ai-accuracy').textContent = '—';
  document.getElementById('grade-chart-total').textContent = dashboard.totalPatients;
  renderPending(patientResult.patients);
  renderAdminPatients();
  renderAdminDoctors(doctorResult.doctors);
  renderAdminClinics(clinicResult.clinics);
  renderAdminUsers(usersResult.users);
  renderActivity(dashboard.activity);
  renderBarChart('screenings-chart', dashboard.dailyScreenings);
  renderBarChart('monthly-chart', dashboard.monthlyScreenings);
  renderGradeChart(dashboard.gradeCounts);
}

initializeAdmin().catch(error => showToast(error.message, 'error'));
