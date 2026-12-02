let selectedRole = 'patient';

function selectRole(role) {
  selectedRole = role;
  document.querySelectorAll('.role-tab').forEach(tab => tab.classList.remove('active'));
  document.querySelector(`[data-role="${role}"]`).classList.add('active');
  document.getElementById('role-label').textContent = role.charAt(0).toUpperCase() + role.slice(1);
}

document.getElementById('login-form').addEventListener('submit', async event => {
  event.preventDefault();
  const button = document.getElementById('login-btn');
  button.disabled = true;
  try {
    const user = await login(
      selectedRole,
      document.getElementById('login-username').value,
      document.getElementById('login-password').value,
    );
    window.location.href = `${user.role.toLowerCase()}.html`;
  } catch (error) {
    showToast(error.message, 'error');
  } finally {
    button.disabled = false;
  }
});
