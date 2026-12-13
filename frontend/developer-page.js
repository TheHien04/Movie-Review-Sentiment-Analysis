(function () {
  'use strict';

  const banner = document.getElementById('dev-server-banner');
  const response = document.getElementById('dev-response');
  const reviewInput = document.getElementById('dev-review');
  const analyzeButton = document.getElementById('dev-analyze-btn');
  const aspectsButton = document.getElementById('dev-aspects-btn');
  const endpoint = function (path) {
    return typeof window.apiUrl === 'function' ? window.apiUrl(path) : path;
  };

  function setBanner(kind, message) {
    if (!banner) return;
    banner.hidden = false;
    banner.className = 'dev-server-banner container dev-server-banner--' + kind;
    banner.textContent = message;
  }

  function setActionsEnabled(enabled) {
    [analyzeButton, aspectsButton].forEach(function (button) {
      if (button) button.disabled = !enabled;
    });
  }

  async function checkServer() {
    setActionsEnabled(false);
    try {
      const res = await fetch(endpoint('/health/ready'), { cache: 'no-store' });
      const health = await res.json();
      if (!res.ok || health.status !== 'ready') {
        const reason = health.shared_state === 'unavailable'
          ? 'The shared usage store is unavailable.'
          : (health.inference_message || 'The API is not ready.');
        throw new Error(health.error || reason);
      }
      if (!health.inference_ready) {
        setBanner('warn', 'API is running, but the model is not ready: ' + (health.inference_message || 'check model setup.'));
        return;
      }
      setBanner('ok', 'Model API ready · v' + (health.version || '—') + ' · ' + (health.model_source || 'model source unavailable'));
      setActionsEnabled(true);
    } catch (error) {
      setBanner('error', 'Cannot reach the local API. Start it with “make serve”, then reload this page.');
      if (response) response.textContent = error.message || 'API unavailable';
    }
  }

  async function request(path, body, button, idleLabel) {
    const text = (reviewInput && reviewInput.value || '').trim();
    if (!text) {
      if (response) response.textContent = 'Enter a movie review before sending the request.';
      if (reviewInput) reviewInput.focus();
      return;
    }

    if (button) {
      button.disabled = true;
      button.setAttribute('aria-busy', 'true');
      button.textContent = 'Requesting…';
    }
    if (response) response.textContent = 'Loading…';

    try {
      const res = await fetch(endpoint(path), {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });
      const data = await res.json().catch(function () { return { error: 'The API returned invalid JSON.' }; });
      if (!res.ok) throw new Error(data.error || 'Request failed (HTTP ' + res.status + ').');
      if (response) response.textContent = JSON.stringify(data, null, 2);
    } catch (error) {
      if (response) response.textContent = JSON.stringify({ error: error.message || 'Request failed.' }, null, 2);
    } finally {
      if (button) {
        button.disabled = false;
        button.removeAttribute('aria-busy');
        button.textContent = idleLabel;
      }
    }
  }

  if (analyzeButton) {
    analyzeButton.addEventListener('click', function () {
      const text = reviewInput ? reviewInput.value.trim() : '';
      request('/api/analyze', { text: text, explain: false, arc: false, aspects: false }, analyzeButton, 'Run sentiment analysis');
    });
  }
  if (aspectsButton) {
    aspectsButton.addEventListener('click', function () {
      const text = reviewInput ? reviewInput.value.trim() : '';
      request('/api/aspects', { text: text }, aspectsButton, 'Analyze review aspects');
    });
  }

  checkServer();
})();
