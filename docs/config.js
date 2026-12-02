/* GUARDIAN 360 V3.2: UNBOUND VERSIONED CANDIDATE. Bind only a verified independent API. No secrets in frontend. */
window.GUARDIAN_API_URL = '';
window.GUARDIAN_PUBLIC_PREVIEW = false;
window.GUARDIAN_REQUIRED_API_VERSION = '2.6.1-public-readonly';
window.GUARDIAN_REQUIRED_RELEASE_ID = 'V32_PUBLIC_BETA_RC3_7139a9d';
window.GUARDIAN_ENABLE_REVOKE_TRANSACTIONS = false;
/* Public telemetry is disabled until consent and data retention are reviewed. */
document.addEventListener('DOMContentLoaded', () => {
  const analytics = document.getElementById('analyticsConsent');
  if (analytics) {analytics.checked=false; analytics.disabled=true;}
  const status = document.getElementById('analyticsStatus');
  if (status) status.textContent='Public telemetry disabled.';
  const admin=document.querySelector('a[href="admin.html"]');
  if (admin) admin.hidden=true;
});
