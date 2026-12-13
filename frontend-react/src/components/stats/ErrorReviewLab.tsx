import { useEffect, useMemo, useState } from 'react';
import { fetchErrorAnalysis, type ErrorAnalysisResult, type ErrorExample } from '../../api/client';

type ErrorFilter = 'all' | 'false_positive' | 'false_negative';
type ErrorSort = 'highest' | 'lowest';
const PAGE_SIZE = 12;

function predictionConfidence(row: ErrorExample): number {
  return Math.max(row.prob_positive, 1 - row.prob_positive);
}

function csvCell(value: string | number): string {
  const raw = typeof value === 'string' && /^\s*[=+\-@]/.test(value) ? `'${value}` : String(value);
  return `"${raw.replace(/"/g, '""')}"`;
}

function exportErrors(rows: ErrorExample[]): void {
  const columns: (keyof ErrorExample)[] = [
    'index', 'true_label', 'predicted_label', 'prob_positive', 'error_type', 'text_preview',
  ];
  const csv = [
    columns.map(csvCell).join(','),
    ...rows.map((row) => columns.map((key) => csvCell(row[key])).join(',')),
  ].join('\r\n');
  const objectUrl = URL.createObjectURL(new Blob([`\uFEFF${csv}`], { type: 'text/csv;charset=utf-8' }));
  const anchor = document.createElement('a');
  anchor.href = objectUrl;
  anchor.download = 'cinesentiment-held-out-error-review.csv';
  anchor.click();
  window.setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
}

export default function ErrorReviewLab() {
  const [result, setResult] = useState<ErrorAnalysisResult | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [refreshKey, setRefreshKey] = useState(0);
  const [filter, setFilter] = useState<ErrorFilter>('all');
  const [sort, setSort] = useState<ErrorSort>('highest');
  const [query, setQuery] = useState('');
  const [page, setPage] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError('');

    fetchErrorAnalysis(500, 0, controller.signal)
      .then(async (firstPage) => {
        const rows = [...firstPage.rows];
        let offset = rows.length;
        while (offset < firstPage.counts.total_errors) {
          const nextPage = await fetchErrorAnalysis(500, offset, controller.signal);
          if (!nextPage.rows.length) break;
          rows.push(...nextPage.rows);
          offset += nextPage.rows.length;
        }
        if (!controller.signal.aborted) setResult({ ...firstPage, rows });
      })
      .catch((reason: unknown) => {
        if (controller.signal.aborted) return;
        setResult(null);
        setError(reason instanceof Error ? reason.message : 'Unable to load held-out errors.');
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });

    return () => controller.abort();
  }, [refreshKey]);

  const filteredRows = useMemo(() => {
    const normalizedQuery = query.trim().toLocaleLowerCase();
    return (result?.rows || [])
      .filter((row) => filter === 'all' || row.error_type === filter)
      .filter((row) => !normalizedQuery || row.text_preview.toLocaleLowerCase().includes(normalizedQuery))
      .sort((a, b) => sort === 'highest'
        ? predictionConfidence(b) - predictionConfidence(a)
        : predictionConfidence(a) - predictionConfidence(b));
  }, [filter, query, result, sort]);

  const pageCount = Math.max(1, Math.ceil(filteredRows.length / PAGE_SIZE));
  const visibleRows = filteredRows.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE);
  const highConfidenceErrorCount = (result?.rows || []).filter((row) => predictionConfidence(row) >= 0.8).length;
  const summary = result?.summary;

  function updateFilter(value: ErrorFilter) {
    setFilter(value);
    setPage(0);
  }

  function updateQuery(value: string) {
    setQuery(value);
    setPage(0);
  }

  return (
    <section className="research-panel error-review-lab" aria-labelledby="error-review-title">
      <div className="panel-heading">
        <div>
          <p className="panel-kicker">FAILURE REVIEW · HELD-OUT TEST</p>
          <h2 id="error-review-title">Inspect the mistakes.</h2>
        </div>
        <span className="panel-index">06</span>
      </div>
      <p className="panel-description">
        Review the saved false positives and false negatives at the frozen 0.50 threshold. These examples describe this test split; keep it out of model and threshold selection.
      </p>

      {loading ? <p className="error-review-state" role="status">Loading saved test errors…</p> : null}
      {error ? (
        <div className="error-review-state is-error" role="alert">
          <span>{error}</span>
          <button className="btn btn-secondary" type="button" onClick={() => setRefreshKey((value) => value + 1)}>Retry</button>
        </div>
      ) : null}

      {result ? (
        <>
          <div className="error-review-summary" aria-label="Held-out error counts">
            <div><span>Errors</span><strong>{summary?.n_errors ?? result.counts.total_errors}</strong></div>
            <div><span>False positives</span><strong>{result.counts.false_positive}</strong></div>
            <div><span>False negatives</span><strong>{result.counts.false_negative}</strong></div>
            <div><span>High-confidence errors</span><strong>{highConfidenceErrorCount}</strong></div>
          </div>
          <p className="error-review-definition">
            High confidence means max(P(Fresh), P(Rotten)) ≥ 80% among saved mistakes. It is the model’s score, not a calibrated chance that a prediction is correct.
          </p>

          <div className="error-review-controls">
            <div className="error-review-filter" role="group" aria-label="Filter error type">
              {([
                ['all', `All · ${result.counts.total_errors}`],
                ['false_positive', `False positive · ${result.counts.false_positive}`],
                ['false_negative', `False negative · ${result.counts.false_negative}`],
              ] as const).map(([value, label]) => (
                <button key={value} type="button" aria-pressed={filter === value} className={filter === value ? 'is-selected' : ''} onClick={() => updateFilter(value)}>
                  {label}
                </button>
              ))}
            </div>
            <label className="error-review-search">
              <span>Search review text</span>
              <input value={query} onChange={(event) => updateQuery(event.target.value)} type="search" placeholder="Find a phrase…" />
            </label>
            <label className="error-review-sort">
              <span>Order by confidence</span>
              <select value={sort} onChange={(event) => setSort(event.target.value as ErrorSort)}>
                <option value="highest">Highest first</option>
                <option value="lowest">Lowest first</option>
              </select>
            </label>
            <button className="btn btn-secondary error-review-export" type="button" disabled={!filteredRows.length} onClick={() => exportErrors(filteredRows)}>
              Export filtered CSV
            </button>
          </div>

          <p className="error-review-count" aria-live="polite">
            {filteredRows.length ? `Showing ${page * PAGE_SIZE + 1}–${Math.min((page + 1) * PAGE_SIZE, filteredRows.length)} of ${filteredRows.length} matching errors` : 'No errors match this search.'}
          </p>
          {visibleRows.length ? (
            <ul className="error-review-list">
              {visibleRows.map((row) => {
                const confidence = predictionConfidence(row);
                const isFalsePositive = row.error_type === 'false_positive';
                return (
                  <li className="error-review-item" key={`${row.index}-${row.error_type}`}>
                    <div className="error-review-item__topline">
                      <span className={`error-review-kind ${isFalsePositive ? 'is-fp' : 'is-fn'}`}>
                        {isFalsePositive ? 'False positive' : 'False negative'}
                      </span>
                      <span className="error-review-labels">Actual {row.true_label === 1 ? 'Fresh' : 'Rotten'} → predicted {row.predicted_label === 1 ? 'Fresh' : 'Rotten'}</span>
                      <strong className={confidence >= 0.8 ? 'is-high-confidence' : ''}>{(confidence * 100).toFixed(1)}% confidence</strong>
                    </div>
                    <blockquote>{row.text_preview}</blockquote>
                    <small>Test row {row.index.toLocaleString()} · P(Fresh) {(row.prob_positive * 100).toFixed(1)}%</small>
                  </li>
                );
              })}
            </ul>
          ) : null}
          {filteredRows.length > PAGE_SIZE ? (
            <nav className="error-review-pagination" aria-label="Error examples pages">
              <button type="button" className="btn btn-secondary" disabled={page === 0} onClick={() => setPage((value) => Math.max(0, value - 1))}>Previous</button>
              <span>Page {page + 1} of {pageCount}</span>
              <button type="button" className="btn btn-secondary" disabled={page + 1 >= pageCount} onClick={() => setPage((value) => Math.min(pageCount - 1, value + 1))}>Next</button>
            </nav>
          ) : null}
          <p className="panel-footnote">
            Source: saved IMDb held-out test error export · n={summary?.n_total?.toLocaleString() ?? '—'} · threshold {((summary?.threshold ?? 0.5) * 100).toFixed(0)}%. Text is limited to the saved 400-character preview. This is descriptive error analysis, not a causal explanation.
          </p>
        </>
      ) : null}
    </section>
  );
}
