import { ChangeEvent, useMemo, useState } from 'react';
import type { EvaluationReport, MonitoringReference } from '../../types/evaluation';
import { formatCount, formatPercent } from '../../types/evaluation';
import '../../styles/reliability.css';

type HumanLabel = 'rotten' | 'fresh' | 'uncertain';
type ReviewedRecord = {
  text: string;
  humanLabel: HumanLabel;
  predictedLabel: 'Rotten' | 'Fresh';
  probabilityFresh: number;
  modelSource: string;
  modelRevision: string;
  labeledAt: string;
};
type ImportedCohort = {
  records: ReviewedRecord[];
  sourceFiles: string[];
  invalidRows: number;
  duplicateRows: number;
  labelConflicts: number;
};

const MAX_FILE_BYTES = 5 * 1024 * 1024;
const MAX_TOTAL_BYTES = 20 * 1024 * 1024;
const MAX_ROWS = 25_000;
const Z_95 = 1.959963984540054;

function parseCsvRows(source: string): string[][] {
  const text = source.replace(/^\uFEFF/, '');
  const rows: string[][] = [];
  let row: string[] = [];
  let cell = '';
  let inQuotes = false;

  for (let index = 0; index < text.length; index += 1) {
    const character = text[index];
    if (inQuotes) {
      if (character === '"' && text[index + 1] === '"') {
        cell += '"';
        index += 1;
      } else if (character === '"') {
        inQuotes = false;
      } else {
        cell += character;
      }
      continue;
    }
    if (character === '"' && cell.length === 0) {
      inQuotes = true;
    } else if (character === ',') {
      row.push(cell);
      cell = '';
    } else if (character === '\n' || character === '\r') {
      if (character === '\r' && text[index + 1] === '\n') index += 1;
      row.push(cell);
      if (row.some((value) => value.length > 0)) rows.push(row);
      row = [];
      cell = '';
    } else {
      cell += character;
    }
  }
  if (inQuotes) throw new Error('A CSV row has an unclosed quoted field.');
  if (cell.length || row.length) {
    row.push(cell);
    if (row.some((value) => value.length > 0)) rows.push(row);
  }
  return rows;
}

function parseReviewedCsv(source: string): { records: ReviewedRecord[]; invalidRows: number } {
  const rows = parseCsvRows(source);
  if (rows.length < 2) throw new Error('The selected CSV has no labeled review rows.');
  const headers = rows[0].map((value) => value.trim().toLocaleLowerCase());
  const column = (name: string) => headers.indexOf(name.toLocaleLowerCase());
  const columns = {
    text: column('text'),
    humanLabel: column('humanLabel'),
    predictedLabel: column('predictedLabel'),
    probabilityFresh: column('probabilityFresh'),
    modelSource: column('modelSource'),
    modelRevision: column('modelRevision'),
    labeledAt: column('labeledAt'),
  };
  const required = ['text', 'humanLabel', 'predictedLabel', 'probabilityFresh', 'labeledAt'] as const;
  const missing = required.filter((name) => columns[name] < 0);
  if (missing.length) throw new Error(`Missing required CSV columns: ${missing.join(', ')}.`);

  const records: ReviewedRecord[] = [];
  let invalidRows = 0;
  for (const row of rows.slice(1)) {
    const text = row[columns.text] || '';
    const label = (row[columns.humanLabel] || '').trim().toLocaleLowerCase();
    const predicted = (row[columns.predictedLabel] || '').trim().toLocaleLowerCase();
    const probabilityFresh = Number(row[columns.probabilityFresh]);
    const labeledAt = (row[columns.labeledAt] || '').trim();
    const humanLabel = label === 'fresh' ? 'fresh' : label === 'rotten' ? 'rotten' : label === 'uncertain' ? 'uncertain' : null;
    const predictedLabel = predicted === 'fresh' ? 'Fresh' : predicted === 'rotten' ? 'Rotten' : null;
    if (!text.trim() || !humanLabel || !predictedLabel
      || !Number.isFinite(probabilityFresh) || probabilityFresh < 0 || probabilityFresh > 1
      || !labeledAt || Number.isNaN(Date.parse(labeledAt))) {
      invalidRows += 1;
      continue;
    }
    records.push({
      text,
      humanLabel,
      predictedLabel,
      probabilityFresh,
      modelSource: columns.modelSource >= 0 ? (row[columns.modelSource] || 'unknown') : 'unknown',
      modelRevision: columns.modelRevision >= 0 ? (row[columns.modelRevision] || 'unversioned') : 'unversioned',
      labeledAt,
    });
    if (records.length > MAX_ROWS) throw new Error(`The import exceeds the ${MAX_ROWS.toLocaleString()} row limit.`);
  }
  if (!records.length) throw new Error('No valid labeled review rows were found in the selected CSV.');
  return { records, invalidRows };
}

function deduplicateRecords(records: ReviewedRecord[]): { records: ReviewedRecord[]; duplicateRows: number; labelConflicts: number } {
  const unique = new Map<string, ReviewedRecord>();
  let duplicateRows = 0;
  let labelConflicts = 0;
  records.forEach((record) => {
    const key = `${record.modelRevision}:${record.text.trim().replace(/\s+/g, ' ').toLocaleLowerCase()}`;
    const previous = unique.get(key);
    if (!previous) {
      unique.set(key, record);
      return;
    }
    duplicateRows += 1;
    if (previous.humanLabel !== record.humanLabel) labelConflicts += 1;
    if (Date.parse(record.labeledAt) > Date.parse(previous.labeledAt)) unique.set(key, record);
  });
  return { records: [...unique.values()], duplicateRows, labelConflicts };
}

function wilsonInterval(successes: number, n: number): [number, number] | null {
  if (n < 1) return null;
  const p = successes / n;
  const z2 = Z_95 * Z_95;
  const denominator = 1 + z2 / n;
  const center = (p + z2 / (2 * n)) / denominator;
  const margin = Z_95 * Math.sqrt((p * (1 - p)) / n + z2 / (4 * n * n)) / denominator;
  return [Math.max(0, center - margin), Math.min(1, center + margin)];
}

function psi(currentCounts: number[], referenceCounts: number[]): number | null {
  if (currentCounts.length !== referenceCounts.length || currentCounts.length === 0) return null;
  const currentTotal = currentCounts.reduce((sum, value) => sum + value, 0);
  const referenceTotal = referenceCounts.reduce((sum, value) => sum + value, 0);
  if (!currentTotal || !referenceTotal) return null;
  const smoothing = 0.5;
  const bins = currentCounts.length;
  return currentCounts.reduce((sum, currentCount, index) => {
    const currentShare = (currentCount + smoothing) / (currentTotal + smoothing * bins);
    const referenceShare = (referenceCounts[index] + smoothing) / (referenceTotal + smoothing * bins);
    return sum + (currentShare - referenceShare) * Math.log(currentShare / referenceShare);
  }, 0);
}

function summarizeRows(rows: ReviewedRecord[]) {
  const labeled = rows.filter((row) => row.humanLabel !== 'uncertain');
  const truePositive = labeled.filter((row) => row.humanLabel === 'fresh' && row.predictedLabel === 'Fresh').length;
  const falsePositive = labeled.filter((row) => row.humanLabel === 'rotten' && row.predictedLabel === 'Fresh').length;
  const falseNegative = labeled.filter((row) => row.humanLabel === 'fresh' && row.predictedLabel === 'Rotten').length;
  const correct = truePositive + labeled.filter((row) => row.humanLabel === 'rotten' && row.predictedLabel === 'Rotten').length;
  const n = labeled.length;
  const freshLabels = labeled.filter((row) => row.humanLabel === 'fresh').length;
  const predictedFresh = rows.filter((row) => row.predictedLabel === 'Fresh').length;
  const ece = Array.from({ length: 10 }, (_, index) => {
    const lower = index / 10;
    const upper = (index + 1) / 10;
    const inBin = labeled.filter((row) => row.probabilityFresh >= lower
      && (index === 9 ? row.probabilityFresh <= upper : row.probabilityFresh < upper));
    if (!inBin.length) return 0;
    const meanProbability = inBin.reduce((sum, row) => sum + row.probabilityFresh, 0) / inBin.length;
    const observedRate = inBin.filter((row) => row.humanLabel === 'fresh').length / inBin.length;
    return (inBin.length / Math.max(1, n)) * Math.abs(meanProbability - observedRate);
  }).reduce((sum, value) => sum + value, 0);
  const bins = Array.from({ length: 10 }, (_, index) => rows.filter((row) => {
    const probability = row.probabilityFresh;
    return probability >= index / 10 && (index === 9 ? probability <= (index + 1) / 10 : probability < (index + 1) / 10);
  }).length);
  return {
    n,
    uncertain: rows.length - n,
    accuracy: n ? correct / n : null,
    accuracyInterval: wilsonInterval(correct, n),
    f1: (2 * truePositive + falsePositive + falseNegative) ? (2 * truePositive) / (2 * truePositive + falsePositive + falseNegative) : null,
    precision: (truePositive + falsePositive) ? truePositive / (truePositive + falsePositive) : null,
    recall: (truePositive + falseNegative) ? truePositive / (truePositive + falseNegative) : null,
    ece: n ? ece : null,
    positiveLabelRate: n ? freshLabels / n : null,
    predictedPositiveRate: rows.length ? predictedFresh / rows.length : null,
    probabilityBins: bins,
  };
}

function formatDelta(value: number | null, baseline: number | undefined): string {
  if (value === null || typeof baseline !== 'number') return '—';
  const delta = (value - baseline) * 100;
  return `${delta > 0 ? '+' : ''}${delta.toFixed(1)} pp`;
}

function monthOf(value: string): string {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? 'Unknown date' : date.toISOString().slice(0, 7);
}

function RiskCoveragePanel({ report }: { report: EvaluationReport }) {
  const curve = report.curves?.val?.risk_coverage_curve;
  const [selectedIndex, setSelectedIndex] = useState(30);
  const points = curve?.points || [];
  const safeIndex = Math.min(selectedIndex, Math.max(0, points.length - 1));
  const selected = points[safeIndex];
  const plottedPoints = useMemo(() => points
    .filter((point) => point.selective_risk !== null)
    .slice()
    .sort((left, right) => left.coverage - right.coverage), [points]);
  const plot = { left: 56, top: 18, width: 550, height: 205 };
  const path = plottedPoints.map((point, index) => {
    const x = plot.left + point.coverage * plot.width;
    const y = plot.top + (1 - (point.selective_risk || 0)) * plot.height;
    return `${index ? 'L' : 'M'} ${x.toFixed(2)} ${y.toFixed(2)}`;
  }).join(' ');

  return (
    <section className="reliability-panel" aria-labelledby="risk-coverage-title">
      <header className="reliability-panel__heading">
        <div><p className="panel-kicker">SELECTIVE PREDICTION · VALIDATION</p><h2 id="risk-coverage-title">When should the model defer?</h2></div>
        <span className="reliability-badge">{formatCount(curve?.n_samples)} validation reviews</span>
      </header>
      <p className="reliability-panel__description">
        Raise the minimum class-confidence cutoff to defer uncertain reviews. Coverage is the share retained; selective risk is the error share among retained. Confidence means max(P(Fresh), P(Rotten)), not a calibrated probability of correctness.
      </p>
      {curve && selected ? (
        <>
          <div className="risk-coverage-layout">
            <figure className="risk-coverage-chart" aria-labelledby="risk-chart-caption">
              <svg viewBox="0 0 640 270" role="img" aria-label="Validation selective risk plotted against retained coverage">
                {[0, 0.25, 0.5, 0.75, 1].map((tick) => (
                  <g key={tick}>
                    <line x1={plot.left} x2={plot.left + plot.width} y1={plot.top + (1 - tick) * plot.height} y2={plot.top + (1 - tick) * plot.height} />
                    <text x={plot.left - 9} y={plot.top + (1 - tick) * plot.height + 4} textAnchor="end">{Math.round(tick * 100)}%</text>
                    <line className="risk-coverage-chart__vertical-grid" x1={plot.left + tick * plot.width} x2={plot.left + tick * plot.width} y1={plot.top} y2={plot.top + plot.height} />
                    <text x={plot.left + tick * plot.width} y={plot.top + plot.height + 19} textAnchor="middle">{Math.round(tick * 100)}%</text>
                  </g>
                ))}
                <path className="risk-coverage-chart__line" d={path} />
                {plottedPoints.map((point) => {
                  const x = plot.left + point.coverage * plot.width;
                  const y = plot.top + (1 - (point.selective_risk || 0)) * plot.height;
                  const isSelected = Math.abs(point.confidence_threshold - selected.confidence_threshold) < 1e-8;
                  return <circle key={point.confidence_threshold} className={isSelected ? 'is-selected' : ''} cx={x} cy={y} r={isSelected ? 5 : 2.6}><title>{`Minimum confidence ${formatPercent(point.confidence_threshold, 0)}; coverage ${formatPercent(point.coverage, 1)}; risk ${formatPercent(point.selective_risk || 0, 1)}`}</title></circle>;
                })}
                <text className="risk-coverage-chart__axis-title" x={plot.left + plot.width / 2} y="263" textAnchor="middle">Coverage · reviews retained</text>
                <text className="risk-coverage-chart__axis-title" transform={`translate(14 ${plot.top + plot.height / 2}) rotate(-90)`} textAnchor="middle">Selective risk · error rate</text>
              </svg>
              <figcaption id="risk-chart-caption">Validation curve · fixed 0.50 prediction threshold · 51 minimum-confidence cutoffs</figcaption>
            </figure>
            <div className="risk-coverage-control">
              <label htmlFor="risk-confidence">Minimum confidence</label>
              <input id="risk-confidence" type="range" min="0" max={Math.max(0, points.length - 1)} step="1" value={safeIndex} onChange={(event) => setSelectedIndex(Number(event.target.value))} />
              <output htmlFor="risk-confidence">{formatPercent(selected.confidence_threshold, 0)}</output>
              <dl>
                <div><dt>Coverage</dt><dd>{formatPercent(selected.coverage, 1)}</dd></div>
                <div><dt>Risk among retained</dt><dd>{formatPercent(selected.selective_risk ?? undefined, 2)}</dd></div>
                <div><dt>Retained / deferred</dt><dd>{formatCount(selected.n_retained)} / {formatCount(selected.n_deferred)}</dd></div>
              </dl>
            </div>
          </div>
          <p className="reliability-panel__note">Exploratory operating curve, not an abstention guarantee. Choose any operating policy on validation; do not use the held-out test curve to select a cutoff. No uncertainty intervals are shown for this exploratory curve.</p>
        </>
      ) : (
        <div className="reliability-empty" role="status">This evaluation artifact predates the risk–coverage output. Run <code>make evaluate</code> once to regenerate all validation and test scores; raw review text is not added to the artifact.</div>
      )}
    </section>
  );
}

function DriftMonitor({ reference }: { reference?: MonitoringReference }) {
  const [cohort, setCohort] = useState<ImportedCohort | null>(null);
  const [importing, setImporting] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [importVersion, setImportVersion] = useState(0);

  const summary = useMemo(() => cohort ? summarizeRows(cohort.records) : null, [cohort]);
  const cohortRevision = cohort?.records[0]?.modelRevision;
  const revisionMatches = Boolean(reference?.model_revision && cohortRevision === reference.model_revision);
  const scorePsi = summary && reference && revisionMatches
    ? psi(summary.probabilityBins, reference.probability_positive_bins.map((bin) => bin.count))
    : null;
  const monthly = useMemo(() => {
    if (!cohort) return [];
    const groups = new Map<string, ReviewedRecord[]>();
    cohort.records.forEach((row) => {
      const key = monthOf(row.labeledAt);
      groups.set(key, [...(groups.get(key) || []), row]);
    });
    return [...groups.entries()].sort(([left], [right]) => left.localeCompare(right)).map(([period, rows]) => ({ period, ...summarizeRows(rows) }));
  }, [cohort]);

  async function importCsv(event: ChangeEvent<HTMLInputElement>) {
    const input = event.currentTarget;
    const files = Array.from(input.files || []);
    input.value = '';
    if (!files.length) return;
    setImporting(true);
    setError('');
    setNotice('');
    try {
      const totalBytes = files.reduce((total, file) => total + file.size, 0);
      if (files.some((file) => file.size > MAX_FILE_BYTES)) throw new Error('Each CSV must be 5 MB or smaller.');
      if (totalBytes > MAX_TOTAL_BYTES) throw new Error('The selected CSV files total more than 20 MB.');
      const parsed = await Promise.all(files.map(async (file) => parseReviewedCsv(await file.text())));
      const parsedRecords = parsed.flatMap((item) => item.records);
      if (parsedRecords.length > MAX_ROWS) throw new Error(`The combined import exceeds the ${MAX_ROWS.toLocaleString()} row limit.`);
      const deduplicated = deduplicateRecords(parsedRecords);
      const revisions = new Set(deduplicated.records.map((record) => record.modelRevision));
      if (revisions.size > 1) {
        throw new Error('These files contain more than one model revision. Import one model revision at a time so score drift is compared with the correct reference.');
      }
      setCohort({
        records: deduplicated.records,
        sourceFiles: files.map((file) => file.name),
        invalidRows: parsed.reduce((sum, item) => sum + item.invalidRows, 0),
        duplicateRows: deduplicated.duplicateRows,
        labelConflicts: deduplicated.labelConflicts,
      });
      setNotice(`Read ${parsedRecords.length.toLocaleString()} valid rows from ${files.length} CSV${files.length === 1 ? '' : 's'}; retained ${deduplicated.records.length.toLocaleString()} unique reviews.`);
      setImportVersion((value) => value + 1);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not read these review labels.');
    } finally {
      setImporting(false);
    }
  }

  function clearCohort() {
    setCohort(null);
    setNotice('Imported monitoring data cleared from this page.');
    setError('');
  }

  return (
    <section className="reliability-panel drift-monitor" aria-labelledby="drift-monitor-title">
      <header className="reliability-panel__heading">
        <div><p className="panel-kicker">MANUAL COHORT · HUMAN-LABELED</p><h2 id="drift-monitor-title">Monitor a reviewed sample.</h2></div>
        <span className={`reliability-badge${reference ? ' is-ready' : ''}`}>{reference ? 'Validation reference loaded' : 'Reference unavailable'}</span>
      </header>
      <p className="reliability-panel__description">
        Import one or more CSVs exported from Analyze after reviewers confirm labels. Files are parsed in this browser only; no review text or labels are uploaded. This is a manual sample monitor, not a production telemetry connection.
      </p>
      <div className="drift-monitor__import">
        <label htmlFor="drift-review-csv">Human-reviewed label CSV</label>
        <input key={importVersion} id="drift-review-csv" type="file" accept=".csv,text/csv" multiple onChange={importCsv} disabled={importing} />
        <span>{importing ? 'Reading CSV locally…' : 'Multiple files supported · 5 MB per file · maximum 25,000 rows'}</span>
      </div>
      {error ? <p className="reliability-message is-error" role="alert">{error}</p> : null}
      {notice ? <p className="reliability-message" role="status" aria-live="polite">{notice}</p> : null}

      {cohort && summary ? (
        <>
          <div className="drift-monitor__source">
            <span>{cohort.sourceFiles.join(' · ')} · model {cohortRevision === 'unversioned' ? 'unversioned' : cohortRevision?.slice(0, 12)}</span>
            <button type="button" className="reliability-text-button" onClick={clearCohort}>Clear imported cohort</button>
          </div>
          {!revisionMatches ? <p className="reliability-message is-warning" role="status">The imported model revision does not match the validation reference. Score-distribution and predicted-class comparisons are withheld; review accuracy and label prevalence remain descriptive for this imported sample.</p> : null}
          <div className="reliability-metrics" aria-label="Reviewed cohort metrics">
            <div><span>Human-labeled n</span><strong>{formatCount(summary.n)}</strong><small>{formatCount(summary.uncertain)} uncertain excluded</small></div>
            <div><span>Accuracy</span><strong>{formatPercent(summary.accuracy, 2)}</strong><small>{summary.accuracyInterval ? `Wilson 95% CI · ${formatPercent(summary.accuracyInterval[0], 1)}–${formatPercent(summary.accuracyInterval[1], 1)}` : 'Not estimable'}</small></div>
            <div><span>F1 · Fresh class</span><strong>{formatPercent(summary.f1, 2)}</strong><small>Human reference labels</small></div>
            <div><span>ECE · 10 bins</span><strong>{formatPercent(summary.ece, 2)}</strong><small>Lower is better; bin-dependent</small></div>
          </div>
          <div className="drift-monitor__comparisons">
            <article>
              <span>Probability-score distribution shift · PSI</span>
              <strong>{scorePsi === null ? '—' : scorePsi.toFixed(4)}</strong>
              <small>Compared with validation P(Fresh) bins, using 10 fixed bins and 0.5-count smoothing.</small>
            </article>
            <article>
              <span>Fresh-label prevalence · cohort − validation</span>
              <strong>{formatDelta(summary.positiveLabelRate, reference?.positive_label_rate)}</strong>
              <small>Descriptive difference; sample selection may change prevalence.</small>
            </article>
            <article>
              <span>Predicted Fresh share · cohort − validation</span>
              <strong>{revisionMatches ? formatDelta(summary.predictedPositiveRate, reference?.predicted_positive_rate) : '—'}</strong>
              <small>Compared only when the model revision matches; prediction uses the saved 0.50 decision.</small>
            </article>
          </div>
          {monthly.length > 0 ? (
            <div className="drift-monthly-wrap" role="region" aria-label="Human-reviewed monthly cohort trend" tabIndex={0}>
              <table className="drift-monthly-table">
                <caption>Monthly reviewed cohorts · Wilson interval assumes independent labels within each cohort.</caption>
                <thead><tr><th scope="col">Month</th><th scope="col">Reviewed n</th><th scope="col">Accuracy</th><th scope="col">95% Wilson interval</th><th scope="col">Fresh-label share</th></tr></thead>
                <tbody>{monthly.map((item) => (
                  <tr key={item.period}>
                    <th scope="row">{item.period}</th>
                    <td>{formatCount(item.n)}</td>
                    <td>{formatPercent(item.accuracy, 1)}</td>
                    <td>{item.accuracyInterval ? `${formatPercent(item.accuracyInterval[0], 1)}–${formatPercent(item.accuracyInterval[1], 1)}` : '—'}</td>
                    <td>{formatPercent(item.positiveLabelRate, 1)}</td>
                  </tr>
                ))}</tbody>
              </table>
            </div>
          ) : null}
          <p className="reliability-panel__note">
            {cohort.duplicateRows ? `${cohort.duplicateRows} duplicate review texts were collapsed to their most recent label. ` : ''}
            {cohort.invalidRows ? `${cohort.invalidRows} malformed rows were skipped. ` : ''}
            {cohort.labelConflicts ? `${cohort.labelConflicts} duplicate reviews had conflicting human labels; newest label retained. ` : ''}
            These results describe the imported sample. A convenience sample is not a population estimate; PSI depends on the chosen bins and has no universal alert cutoff. Review sampling, model version, and labeling policy before acting on a change.
          </p>
        </>
      ) : (
        <div className="reliability-empty" role="status">
          No monitoring cohort is loaded. Export human-reviewed labels from Analyze to create a local sample. The app does not fabricate monitoring results or send automatic events.
        </div>
      )}
    </section>
  );
}

export default function ReliabilityLab({ report }: { report: EvaluationReport }) {
  return (
    <div className="reliability-lab">
      <RiskCoveragePanel report={report} />
      <DriftMonitor reference={report.monitoring_reference?.val} />
    </div>
  );
}
