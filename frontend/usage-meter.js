/** Displays server-side API usage, with a clearly labeled local fallback. */
(function () {
  'use strict';

  const STORAGE_KEY = 'cinesentiment_usage';
  let dailyLimit = 50;
  let requestCount = 0;
  let countSource = 'local';

  function todayKey() {
    return new Date().toISOString().slice(0, 10);
  }

  function loadLocal() {
    try {
      const saved = JSON.parse(localStorage.getItem(STORAGE_KEY) || '{}');
      return saved.date === todayKey() ? Math.max(0, Number(saved.count) || 0) : 0;
    } catch (_) {
      return 0;
    }
  }

  function saveLocal(count) {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify({ date: todayKey(), count: count }));
    } catch (_) { /* storage can be unavailable in private browsing */ }
  }

  function render() {
    const element = document.getElementById('usage-meter');
    if (!element) return;
    const left = Math.max(0, dailyLimit - requestCount);
    const label = countSource === 'server' ? 'API usage' : 'Local estimate';
    const suffix = left === 0 ? 'daily limit reached' : left + ' remaining today';
    element.textContent = label + ' · ' + requestCount.toLocaleString() + ' / ' +
      dailyLimit.toLocaleString() + ' requests · ' + suffix;
    element.classList.toggle('usage-meter--limit', left === 0);
  }

  async function syncFromServer() {
    const url = typeof window.apiUrl === 'function' ? window.apiUrl('/api/usage') : '/api/usage';
    const res = await fetch(url, { cache: 'no-store' });
    if (!res.ok) throw new Error('Usage endpoint unavailable');
    const data = await res.json();
    if (typeof data.daily_limit !== 'number' || typeof data.count !== 'number') return;
    dailyLimit = Math.max(0, data.daily_limit);
    requestCount = Math.max(0, data.count);
    countSource = 'server';
    saveLocal(requestCount);
    window.usageMeter.limit = dailyLimit;
    window.usageMeter.tier = data.tier || 'free';
    render();
  }

  const localCount = loadLocal();
  requestCount = localCount;
  window.usageMeter = {
    limit: dailyLimit,
    tier: 'free',
    record: function (amount) {
      const next = loadLocal() + Math.max(1, Number(amount) || 1);
      saveLocal(next);
      if (countSource !== 'server') requestCount = next;
      render();
      syncFromServer().catch(function () { /* local estimate remains available */ });
      return next <= dailyLimit;
    },
    canUse: function (amount) {
      return requestCount + Math.max(1, Number(amount) || 1) <= dailyLimit;
    },
    render: render,
    getCount: function () { return requestCount; },
    refresh: function () { return syncFromServer().catch(function () { render(); }); },
  };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', render, { once: true });
  } else {
    render();
  }
  syncFromServer().catch(function () { /* local estimate remains available */ });
})();
