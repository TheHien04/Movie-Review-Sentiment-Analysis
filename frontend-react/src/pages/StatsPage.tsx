import { useCallback, useEffect, useMemo, useState } from 'react';
import { fetchStatsReport } from '../api/client';
import '../styles/stats.css';
import ClassDistribution from '../components/stats/ClassDistribution';
import ConfidenceIntervalChart from '../components/stats/ConfidenceIntervalChart';
import ConfusionMatrix from '../components/stats/ConfusionMatrix';
import ErrorReviewLab from '../components/stats/ErrorReviewLab';
import ReliabilityLab from '../components/stats/ReliabilityLab';
import {
  formatCount,
  formatPercent,
  type EvaluationMetricName,
  primaryMetricLabels,
  type EvaluationReport,
  type EvaluationSplitName,
  type MetricInterval,
  type PairedScoreDifference,
  type ProbabilityScoreName,
  type PrimaryMetricName,
} from '../types/evaluation';

const metricNames = Object.keys(primaryMetricLabels) as PrimaryMetricName[];
const exportMetricLabels: Record<EvaluationMetricName, string> = {
  ...primaryMetricLabels,
  roc_auc: 'ROC-AUC',
  average_precision: 'Average precision',
  brier_score: 'Brier score',
  log_loss: 'Log loss',
  ece: 'ECE (10-bin)',
};
const exportMetricNames = Object.keys(exportMetricLabels) as EvaluationMetricName[];
const pairedScoreColumns: {
  key: ProbabilityScoreName;
  label: string;
  asPercent: boolean;
  direction: string;
}[] = [
  { key: 'roc_auc', label: 'ROC-AUC', asPercent: true, direction: 'higher better' },
  { key: 'average_precision', label: 'Average precision', asPercent: true, direction: 'higher better' },
  { key: 'brier_score', label: 'Brier', asPercent: false, direction: 'lower better' },
  { key: 'log_loss', label: 'Log loss', asPercent: false, direction: 'lower better' },
  { key: 'ece_10_bin', label: 'ECE · 10 bins', asPercent: false, direction: 'lower better' },
];

function formatReportDate(value?: string): string {
  if (!value) return 'Not provided';
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? value
    : new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' }).format(date);
}

function csvCell(value: string | number): string {
  return `"${String(value).replace(/"/g, '""')}"`;
}

function formatScore(value?: number): string {
  return typeof value === 'number' && Number.isFinite(value) ? value.toFixed(4) : '—';
}

function intervalNote(interval: MetricInterval | undefined, asPercent: boolean): string | null {
  if (!interval) return null;
  const format = asPercent ? formatPercent : formatScore;
  return `95% CI · ${format(interval.low)}–${format(interval.high)}`;
}

function formatDelta(value: number, asPercent: boolean): string {
  const sign = value > 0 ? '+' : '';
  return asPercent ? `${sign}${(value * 100).toFixed(2)} pp` : `${sign}${value.toFixed(4)}`;
}

function baselineLabel(name: string): string {
  return ({
    tfidf_logistic: 'TF-IDF logistic regression',
    tfidf_naive_bayes: 'TF-IDF naïve Bayes',
    tfidf_svm: 'TF-IDF linear SVM',
  } as Record<string, string>)[name] || name.replace(/_/g, ' ');
}

function downloadSplitCsv(report: EvaluationReport, splitName: EvaluationSplitName): void {
  const split = report.splits?.[splitName];
  if (!split?.metrics) return;

  const header = ['metric', 'estimate', 'ci_low_95', 'ci_high_95', 'split', 'n_samples', 'threshold', 'model_source', 'report_generated_at'];
  const rows = exportMetricNames
    .filter((name) => typeof split.metrics?.[name] === 'number')
    .map((name) => {
      const interval = split.confidence_intervals?.[name];
      return [
        exportMetricLabels[name],
        split.metrics?.[name] ?? '',
        interval?.low ?? '',
        interval?.high ?? '',
        splitName,
        split.n_samples ?? '',
        report.protocol?.decision_threshold ?? '',
        report.model_source ?? '',
        report.generated_at ?? '',
      ].map(csvCell);
    });
  const blob = new Blob([`\uFEFF${[header.map(csvCell).join(','), ...rows.map((row) => row.join(','))].join('\r\n')}`], {
    type: 'text/csv;charset=utf-8',
  });
  const objectUrl = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = objectUrl;
  anchor.download = `cinesentiment-${splitName}-metrics.csv`;
  anchor.click();
  window.setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
}

export default function StatsPage() {
  const [report, setReport] = useState<EvaluationReport | null>(null);
  const [splitName, setSplitName] = useState<EvaluationSplitName>('test');
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);
  const [refreshKey, setRefreshKey] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError('');

    fetchStatsReport(controller.signal)
      .then((result) => setReport(result))
      .catch((reason: unknown) => {
        if (controller.signal.aborted) return;
        setReport(null);
        setError(reason instanceof Error ? reason.message : 'Unable to load the evaluation report.');
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });

    return () => controller.abort();
  }, [refreshKey]);

  const split = report?.splits?.[splitName];
  const metrics = split?.metrics;
  const pairedComparisons = report?.hypothesis_tests?.test?.comparisons || {};
  const primaryRows = useMemo(() => metricNames.filter((name) =>
    typeof metrics?.[name] === 'number' && Number.isFinite(metrics[name])
  ), [metrics]);

  const validationAccuracy = report?.splits?.val?.metrics?.accuracy;
  const testAccuracy = report?.splits?.test?.metrics?.accuracy;
  const splitAccuracyDelta = typeof validationAccuracy === 'number' && typeof testAccuracy === 'number'
    ? (testAccuracy - validationAccuracy) * 100
    : null;

  const refresh = useCallback(() => setRefreshKey((key) => key + 1), []);

  return (
    <div className="research-page">
      <header className="research-intro">
        <div className="research-intro__copy">
          <p className="eyebrow">Model evaluation · Research lab</p>
          <h1 id="stats-title">Performance,<br /><em>with context.</em></h1>
          <p className="lead">
            Inspect measured results, uncertainty, and class-level errors from the saved evaluation artifact.
          </p>
        </div>
        <div className="research-intro__status" aria-live="polite">
          <span className="status-kicker">REPORT STATUS</span>
          <strong className={loading ? 'status-value is-loading' : error ? 'status-value is-error' : 'status-value is-ready'}>
            {loading ? 'Refreshing report' : error ? 'Report unavailable' : 'Evaluation loaded'}
          </strong>
          <span>{report?.model_source || report?.data_source || 'Generated evaluation artifact'}</span>
          <button className="text-button" type="button" onClick={refresh} disabled={loading}>
            Refresh data
          </button>
        </div>
      </header>

      {error && (
        <section className="research-error" role="alert">
          <div><strong>Could not load model results.</strong><p>{error}</p></div>
          <button className="btn btn-secondary" type="button" onClick={refresh} disabled={loading}>Try again</button>
        </section>
      )}

      {loading && !report ? (
        <div className="research-loading" role="status">Loading the evaluation artifact…</div>
      ) : null}

      {report && !split && !loading ? (
        <div className="research-loading" role="status">
          No {splitName === 'test' ? 'held-out test' : 'validation'} results are present in this report.
        </div>
      ) : null}

      {report && split ? (
        <>
          <section className="research-toolbar" aria-label="Evaluation controls">
            <div>
              <span className="toolbar-label">Evaluation split</span>
              <div className="split-switch" role="group" aria-label="Choose evaluation split">
                {(['test', 'val'] as const).map((name) => (
                  <button
                    key={name}
                    type="button"
                    className={splitName === name ? 'is-selected' : ''}
                    aria-pressed={splitName === name}
                    disabled={!report.splits?.[name]}
                    onClick={() => setSplitName(name)}
                  >
                    {name === 'test' ? 'Held-out test' : 'Validation'}
                  </button>
                ))}
              </div>
            </div>
            <div className="toolbar-meta">
              <span>{formatCount(split.n_samples)} reviews</span>
              <span>Decision threshold · {formatPercent(report.protocol?.decision_threshold ?? 0.5, 0)}</span>
            </div>
            <button className="btn btn-secondary export-button" type="button" disabled={!metrics} onClick={() => downloadSplitCsv(report, splitName)}>
              <svg viewBox="0 0 20 20" fill="none" aria-hidden="true"><path d="M10 2.75v9.5m0 0 3.5-3.5M10 12.25l-3.5-3.5M3.25 13.5v2.75h13.5V13.5" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" /></svg>
              Export split CSV
            </button>
          </section>

          <section className="metric-snapshot-grid" aria-label={`${splitName} performance metrics`}>
            {primaryRows.map((name) => {
              const value = metrics?.[name];
              const interval = split.confidence_intervals?.[name];
              return (
                <article className="metric-snapshot" key={name}>
                  <span className="metric-snapshot__label">{primaryMetricLabels[name]}</span>
                  <strong>{formatPercent(value)}</strong>
                  {interval
                    ? <span className="metric-snapshot__note">95% CI · {formatPercent(interval.low)}–{formatPercent(interval.high)}</span>
                    : <span className="metric-snapshot__note">Interval not available</span>}
                </article>
              );
            })}
          </section>

          <section className="research-grid research-grid--primary">
            <article className="research-panel interval-panel">
              <div className="panel-heading">
                <div><p className="panel-kicker">UNCERTAINTY</p><h2>How stable are the estimates?</h2></div>
                <span className="panel-index">01</span>
              </div>
              <p className="panel-description">Point estimates and class-stratified 95% bootstrap intervals for the selected split.</p>
              <ConfidenceIntervalChart split={split} />
              <p className="panel-footnote">Intervals reflect resampling uncertainty within this dataset. They do not measure domain shift or guarantee performance on future reviews.</p>
            </article>

            <article className="research-panel distribution-panel">
              <div className="panel-heading">
                <div><p className="panel-kicker">DATA COMPOSITION</p><h2>Review labels</h2></div>
                <span className="panel-index">02</span>
              </div>
              <p className="panel-description">Class balance for the selected evaluation split.</p>
              <ClassDistribution matrix={split.confusion_matrix} />
              <div className="split-difference">
                <span>Test − validation accuracy</span>
                <strong>{splitAccuracyDelta === null ? '—' : `${splitAccuracyDelta > 0 ? '+' : ''}${splitAccuracyDelta.toFixed(2)} pp`}</strong>
                <small>Descriptive difference only; the splits are not a paired significance test.</small>
              </div>
            </article>
          </section>

          <section className="research-grid research-grid--secondary">
            <article className="research-panel matrix-panel">
              <div className="panel-heading">
                <div><p className="panel-kicker">ERROR PROFILE</p><h2>Confusion matrix</h2></div>
                <span className="panel-index">03</span>
              </div>
              <p className="panel-description">Cell percentages use the true-label row, making class-specific error rates comparable.</p>
              <ConfusionMatrix matrix={split.confusion_matrix} />
            </article>

            <article className="research-panel secondary-metrics-panel">
              <div className="panel-heading">
                <div><p className="panel-kicker">ADDITIONAL MEASURES</p><h2>Ranking &amp; balance</h2></div>
                <span className="panel-index">04</span>
              </div>
              <dl className="secondary-measures">
                <div>
                  <dt>ROC-AUC <span>Ranking across thresholds</span></dt>
                  <dd>
                    {formatPercent(metrics?.roc_auc)}
                    {intervalNote(split.confidence_intervals?.roc_auc, true)
                      ? <small>{intervalNote(split.confidence_intervals?.roc_auc, true)}</small>
                      : null}
                  </dd>
                </div>
                <div>
                  <dt>Average precision <span>Precision–recall summary</span></dt>
                  <dd>
                    {formatPercent(metrics?.average_precision)}
                    {intervalNote(split.confidence_intervals?.average_precision, true)
                      ? <small>{intervalNote(split.confidence_intervals?.average_precision, true)}</small>
                      : null}
                  </dd>
                </div>
                <div><dt>Balanced accuracy <span>Mean class recall</span></dt><dd>{formatPercent(split.derived?.balanced_accuracy)}</dd></div>
                <div><dt>Error rate <span>Incorrect predictions / all reviews</span></dt><dd>{formatPercent(split.derived?.error_rate)}</dd></div>
                <div>
                  <dt>Brier score <span>Probability score; lower is better</span></dt>
                  <dd>
                    {formatScore(metrics?.brier_score)}
                    {intervalNote(split.confidence_intervals?.brier_score, false)
                      ? <small>{intervalNote(split.confidence_intervals?.brier_score, false)}</small>
                      : null}
                  </dd>
                </div>
                <div>
                  <dt>Log loss <span>Probability score; lower is better</span></dt>
                  <dd>
                    {formatScore(metrics?.log_loss)}
                    {intervalNote(split.confidence_intervals?.log_loss, false)
                      ? <small>{intervalNote(split.confidence_intervals?.log_loss, false)}</small>
                      : null}
                  </dd>
                </div>
                <div>
                  <dt>ECE <span>10 equal-width bins</span></dt>
                  <dd>
                    {formatScore(metrics?.ece)}
                    {intervalNote(split.confidence_intervals?.ece, false)
                      ? <small>{intervalNote(split.confidence_intervals?.ece, false)}</small>
                      : null}
                  </dd>
                </div>
              </dl>
              <p className="panel-footnote">Threshold-dependent scores use the reported operating point. Brier and log loss are overall probability scores; ECE depends on binning. Intervals condition on this fixed model and split.</p>
            </article>
          </section>

          {splitName === 'test' && Object.keys(pairedComparisons).length > 0 ? (
            <section className="research-panel paired-score-panel" aria-labelledby="paired-score-title">
              <div className="panel-heading">
                <div>
                  <p className="panel-kicker">PAIRED MODEL COMPARISON</p>
                  <h2 id="paired-score-title">Score gaps on the same reviews</h2>
                </div>
                <span className="panel-index">05</span>
              </div>
              <p className="panel-description">
                Bonferroni simultaneous 95% family-wise intervals across 21 paired metric gaps; 20,000 class-stratified bootstrap resamples.
              </p>
              <div className="paired-score-table-wrap" role="region" aria-label="Paired probability-score differences" tabIndex={0}>
                <table className="paired-score-table">
                  <thead>
                    <tr>
                      <th scope="col">Baseline</th>
                      {pairedScoreColumns.map((column) => (
                        <th scope="col" key={column.key}>
                          {column.label}<small>{column.direction}</small>
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {Object.entries(pairedComparisons).map(([name, comparison]) => (
                      <tr key={name}>
                        <th scope="row">{baselineLabel(name)}</th>
                        {pairedScoreColumns.map((column) => {
                          const difference: PairedScoreDifference | undefined =
                            comparison.paired_probability_score_difference?.[column.key];
                          return (
                            <td key={column.key}>
                              {difference ? (
                                <>
                                  <strong>{formatDelta(difference.mean_diff, column.asPercent)}</strong>
                                  <small>FW95 CI · {formatDelta(difference.ci_low, column.asPercent)} to {formatDelta(difference.ci_high, column.asPercent)}</small>
                                </>
                              ) : '—'}
                            </td>
                          );
                        })}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <p className="panel-footnote">
                Δ = DistilBERT − baseline. FW95 intervals use Bonferroni adjustment across all 21 baseline-by-metric comparisons (three baselines × accuracy, F1, and five probability scores); no separate score p-values are added. Corrected McNemar/accuracy/F1 tests remain the pre-specified hypothesis-test family. Positive deltas favor DistilBERT for ROC-AUC and average precision; negative deltas favor it for loss/error scores.
              </p>
            </section>
          ) : null}

          {splitName === 'test' ? <ErrorReviewLab /> : null}

          <ReliabilityLab report={report} />

          <section className="methodology-strip" aria-label="Evaluation method">
            <div><span>DATA SOURCE</span><strong>{report.data_source || 'Evaluation artifact'}</strong></div>
            <div><span>GENERATED</span><strong>{formatReportDate(report.generated_at)}</strong></div>
            <div><span>REPORT SPLIT</span><strong>{report.protocol?.primary_report_split || 'Test'}</strong></div>
            <p>{report.methodology || report.protocol?.bootstrap || 'See the full report for the evaluation protocol and limitations.'}</p>
          </section>

          <nav className="research-links" aria-label="More model research">
            <a href="/evaluation.html">Full evaluation workspace <span aria-hidden="true">↗</span></a>
            <a href="/insights.html">ROC, calibration &amp; thresholds <span aria-hidden="true">↗</span></a>
            <a href="/artifacts/results/evaluation.json" download>Download source report <span aria-hidden="true">↓</span></a>
          </nav>
        </>
      ) : null}
    </div>
  );
}
