/**
 * Bind home hero stats from measured evaluation artifact.
 */
(function () {
  const ratingEl = document.querySelector('.cinema-hero__rating span:last-child');
  if (!ratingEl) return;

  const url = window.apiUrl('/artifacts/results/evaluation.json');

  fetch(url)
    .then(function (res) {
      if (!res.ok) throw new Error('artifact missing');
      return res.json();
    })
    .then(function (artifact) {
      const test = artifact.splits && artifact.splits.test;
      const m = test && test.metrics;
      if (!m) return;

      const acc = (m.accuracy * 100).toFixed(1);
      const f1 = (m.f1 * 100).toFixed(1);
      const auc =
        typeof m.roc_auc === 'number' ? (m.roc_auc * 100).toFixed(1) : null;
      const n = Number(test.derived && test.derived.n_samples);
      const sampleCount = Number.isFinite(n) && n > 0
        ? n.toLocaleString() + ' reviews · '
        : '';
      const intervals = m.confidence_intervals || {};
      function interval(metric) {
        const bounds = intervals[metric];
        if (
          !bounds ||
          !Number.isFinite(bounds.low) ||
          !Number.isFinite(bounds.high)
        ) return '';
        return ' (95% CI ' + (bounds.low * 100).toFixed(1) + '–' +
          (bounds.high * 100).toFixed(1) + ')';
      }
      ratingEl.textContent =
        'n=' + (sampleCount || '— ') + acc + '% accuracy' + interval('accuracy') +
        ' · ' + f1 + '% F1' + interval('f1') +
        (auc ? ' · ROC-AUC ' + auc + '%' : '') + ' · threshold 50%';
    })
    .catch(function () {
      ratingEl.textContent = 'Evaluation report is not available yet';
    });
})();
