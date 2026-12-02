/* Shared browser presentation and API helpers. Business data stays on the server. */

const GRADE_LABELS = [
  { grade: 0, label: 'No DR', severity: 'Normal', color: '#059669' },
  { grade: 1, label: 'Mild NPDR', severity: 'Low Risk', color: '#34d399' },
  { grade: 2, label: 'Moderate NPDR', severity: 'Medium Risk', color: '#d97706' },
  { grade: 3, label: 'Severe NPDR', severity: 'High Risk', color: '#f97316' },
  { grade: 4, label: 'Proliferative DR', severity: 'Critical', color: '#dc2626' },
];

async function apiRequest(path, options = {}) {
  const response = await fetch(path, {
    credentials: 'same-origin',
    ...options,
    headers: {
      ...(options.body instanceof FormData ? {} : { 'Content-Type': 'application/json' }),
      ...options.headers,
    },
  });
  const result = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(result.error || `Request failed (${response.status})`);
  return result;
}

async function login(role, username, password) {
  const result = await apiRequest('/api/login', {
    method: 'POST',
    body: JSON.stringify({ role, username, password }),
  });
  return result.user;
}

async function getCurrentUser() {
  try {
    const result = await apiRequest('/api/session');
    return result.user;
  } catch (error) {
    if (error.message === 'Authentication required') return null;
    throw error;
  }
}

async function checkAuth(requiredRole) {
  const user = await getCurrentUser();
  if (!user || (requiredRole && user.role.toLowerCase() !== requiredRole && user.role.toLowerCase() !== 'admin')) {
    window.location.href = 'index.html';
    return null;
  }
  return user;
}

async function logout() {
  try {
    await apiRequest('/api/logout', { method: 'POST', body: '{}' });
  } finally {
    window.location.href = 'index.html';
  }
}

function switchSection(sectionId) {
  document.querySelectorAll('.content-section').forEach(section => section.classList.remove('active'));
  document.querySelectorAll('.sidebar-link').forEach(link => link.classList.remove('active'));
  document.getElementById(sectionId)?.classList.add('active');
  document.querySelector(`[data-section="${sectionId}"]`)?.classList.add('active');
}

function formatDate(dateString) {
  if (!dateString) return '—';
  const date = new Date(`${dateString.slice(0, 10)}T00:00:00`);
  return Number.isNaN(date.getTime()) ? dateString : date.toLocaleDateString('en-IN', {
    day: '2-digit',
    month: 'short',
    year: 'numeric',
  });
}

function calculateAgeFromDob(value) {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
  if (!match) return null;
  const [, yearText, monthText, dayText] = match;
  const year = Number(yearText);
  const month = Number(monthText);
  const day = Number(dayText);
  const birthDate = new Date(year, month - 1, day);
  if (
    birthDate.getFullYear() !== year
    || birthDate.getMonth() !== month - 1
    || birthDate.getDate() !== day
  ) return null;

  const today = new Date();
  let age = today.getFullYear() - year;
  if (
    today.getMonth() + 1 < month
    || (today.getMonth() + 1 === month && today.getDate() < day)
  ) age -= 1;
  return age >= 1 && age <= 120 ? age : null;
}

function setupCalculatedAgePreview(dobInputId, agePreviewId) {
  const dobInput = document.getElementById(dobInputId);
  const agePreview = document.getElementById(agePreviewId);
  const updatePreview = () => {
    const age = calculateAgeFromDob(dobInput.value);
    agePreview.textContent = age === null ? '—' : `${age} years`;
  };
  dobInput.addEventListener('input', updatePreview);
  dobInput.addEventListener('change', updatePreview);
  dobInput.form.addEventListener('reset', () => window.setTimeout(updatePreview, 0));
  updatePreview();
}

function getGradeInfo(grade) {
  return GRADE_LABELS[grade] || GRADE_LABELS[0];
}

function getStatusBadge(status) {
  if (status === 'Reviewed') return '<span class="badge badge-success">✓ Reviewed</span>';
  if (status === 'Pending') return '<span class="badge badge-warning">⏳ Pending</span>';
  if (status === 'Rejected') return '<span class="badge badge-danger">✗ Rejected</span>';
  return `<span class="badge badge-neutral">${escapeHtml(status)}</span>`;
}

function getEyeStatusBadge(status) {
  if (status === 'Not screened') return '<span class="badge badge-neutral">Not screened</span>';
  if (status === 'Clear') return '<span class="badge badge-success">Clear</span>';
  if (status === 'Mild DR' || status === 'Mild NPDR') return '<span class="badge badge-info">Mild DR</span>';
  if (status === 'DR Detected' || status === 'Moderate NPDR') return '<span class="badge badge-warning">DR Detected</span>';
  if (status === 'Severe DR' || status === 'Severe NPDR' || status === 'Proliferative DR') return '<span class="badge badge-danger">Severe DR</span>';
  return '<span class="badge badge-neutral">Not uploaded</span>';
}

function getPriorityBadge(priority) {
  const labels = { 1: 'Urgent', 2: 'High', 3: 'Medium', 4: 'Low' };
  const safePriority = Number.isInteger(Number(priority)) && priority >= 1 && priority <= 4 ? priority : 4;
  return `<span class="priority-badge priority-${safePriority}">${labels[safePriority]}</span>`;
}

function getInitials(name) {
  return name.split(' ').map(word => word[0]).join('').substring(0, 2).toUpperCase();
}

function escapeHtml(value) {
  return String(value ?? '').replace(/[&<>"']/g, character => ({
    '&': '&amp;',
    '<': '&lt;',
    '>': '&gt;',
    '"': '&quot;',
    "'": '&#39;',
  })[character]);
}

function showToast(message, type = 'info') {
  let container = document.querySelector('.toast-container');
  if (!container) {
    container = document.createElement('div');
    container.className = 'toast-container';
    document.body.appendChild(container);
  }
  const icons = { success: '✓', error: '✗', warning: '⚠', info: 'ℹ' };
  const toast = document.createElement('div');
  toast.className = `toast ${type}`;
  toast.textContent = `${icons[type] || 'ℹ'} ${message}`;
  container.appendChild(toast);
  setTimeout(() => {
    toast.style.opacity = '0';
    toast.style.transform = 'translateX(100%)';
    setTimeout(() => toast.remove(), 300);
  }, 3500);
}

function setupUploadZone(zoneId, inputId) {
  const zone = document.getElementById(zoneId);
  const input = document.getElementById(inputId);
  if (!zone || !input) return;

  zone.addEventListener('click', () => input.click());
  zone.addEventListener('dragover', event => {
    event.preventDefault();
    zone.classList.add('dragover');
  });
  zone.addEventListener('dragleave', () => zone.classList.remove('dragover'));
  zone.addEventListener('drop', event => {
    event.preventDefault();
    zone.classList.remove('dragover');
    if (event.dataTransfer.files.length) {
      input.files = event.dataTransfer.files;
      handleFilePreview(input, zone);
    }
  });
  input.addEventListener('change', () => handleFilePreview(input, zone));
}

function handleFilePreview(input, zone) {
  const file = input.files[0];
  if (!file) return;
  if (!window.UPLOADED_FILES) window.UPLOADED_FILES = {};
  window.UPLOADED_FILES[input.id] = file;
  const reader = new FileReader();
  reader.onload = event => {
    zone.classList.add('has-image');
    zone.querySelector('.upload-preview')?.remove();
    zone.querySelector('.preview-text')?.remove();
    const preview = document.createElement('img');
    preview.src = event.target.result;
    preview.className = 'upload-preview';
    preview.alt = 'Uploaded scan';
    const text = document.createElement('span');
    text.className = 'preview-text';
    text.style.cssText = 'margin-top:8px;font-size:0.78rem;';
    text.textContent = `✓ ${file.name}`;
    zone.append(preview, text);
  };
  reader.readAsDataURL(file);
}

function populateNavbar(user) {
  const userElement = document.getElementById('navbar-user');
  if (!userElement || !user) return;
  userElement.querySelector('.user-name').textContent = user.name;
  userElement.querySelector('.user-role').textContent = user.role;
  userElement.querySelector('.user-avatar').textContent = getInitials(user.name);
}
