import { useEffect, useMemo, useRef, useState } from 'react';
import { predictCsv, type BatchPrediction, type BatchProgress } from '../api/client';
import '../styles/tools.css';

const MAX_FILE_BYTES = 10 * 1024 * 1024;
const PAGE_SIZE = 25;
type SentimentFilter = 'all' | 'fresh' | 'rotten';

function csvCell(value: string | number): string {
  const text = String(value);
  const safe = /^[\t\r ]*[=+\-@]/.test(text) ? `'${text}` : text;
  return `"${safe.replace(/"/g, '""')}"`;
}

function downloadResults(results: BatchPrediction[], modelSource: string) {
  const header = ['review', 'sentiment', 'confidence', 'probability_fresh', 'model_source'];
  const rows = results.map((result) => [
    result.text,
    result.label === 1 ? 'Fresh' : 'Rotten',
    result.confidence,
    result.probability_positive ?? (result.label === 1 ? result.confidence : 1 - result.confidence),
    result.model_source || modelSource || 'unknown',
  ]);
  const csv = `\uFEFF${[header, ...rows].map((row) => row.map(csvCell).join(',')).join('\r\n')}`;
  const url = URL.createObjectURL(new Blob([csv], { type: 'text/csv;charset=utf-8' }));
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = 'cinesentiment-batch-results.csv';
  anchor.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function preview(value: string): string {
  const text = value.replace(/\s+/g, ' ').trim();
  return text.length > 180 ? `${text.slice(0, 180)}…` : text;
}

export default function BatchPage() {
  const controllerRef = useRef<AbortController | null>(null);
  const [file, setFile] = useState<File | null>(null);
  const [results, setResults] = useState<BatchPrediction[]>([]);
  const [modelSource, setModelSource] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [status, setStatus] = useState('');
  const [progress, setProgress] = useState<BatchProgress | null>(null);
  const [filter, setFilter] = useState<SentimentFilter>('all');
  const [page, setPage] = useState(0);

  useEffect(() => () => controllerRef.current?.abort(), []);

  function selectFile(next: File | null) {
    setError('');
    setStatus('');
    setResults([]);
    setModelSource('');
    setProgress(null);
    setPage(0);
    if (!next) {
      setFile(null);
      return;
    }
    if (!next.name.toLowerCase().endsWith('.csv')) {
      setFile(null);
      setError('Choose a .csv file.');
      return;
    }
    if (next.size > MAX_FILE_BYTES) {
      setFile(null);
      setError('This file is larger than 10 MB. Split it into smaller CSV files and try again.');
      return;
    }
    setFile(next);
  }

  async function analyzeFile() {
    if (!file) {
      setError('Choose a CSV file first.');
      return;
    }
    const controller = new AbortController();
    controllerRef.current?.abort();
    controllerRef.current = controller;
    setLoading(true);
    setError('');
    setStatus('Starting streamed analysis…');
    setProgress({ processed: 0, batchSize: 0 });
    setResults([]);
    setPage(0);

    try {
      const response = await predictCsv(file, (next) => {
        setProgress(next);
        setStatus(`Analyzed ${next.processed.toLocaleString()} reviews so far…`);
      }, controller.signal);
      if (controller.signal.aborted) return;
      setResults(response.results);
      setModelSource(response.model_source);
      setStatus(`Finished ${response.results.length.toLocaleString()} reviews.`);
      setFilter('all');
    } catch (reason) {
      if (!controller.signal.aborted) {
        setError(reason instanceof Error ? reason.message : 'The CSV could not be analyzed.');
        setStatus('');
        setProgress(null);
      }
    } finally {
      if (controllerRef.current === controller) {
        controllerRef.current = null;
        setLoading(false);
      }
    }
  }

  function cancelAnalysis() {
    controllerRef.current?.abort();
    controllerRef.current = null;
    setLoading(false);
    setProgress(null);
    setStatus('Analysis cancelled.');
  }

  const freshCount = useMemo(() => results.reduce((count, row) => count + (row.label === 1 ? 1 : 0), 0), [results]);
  const rottenCount = results.length - freshCount;
  const filteredResults = useMemo(() => results.filter((row) => (
    filter === 'all' || (filter === 'fresh' ? row.label === 1 : row.label === 0)
  )), [filter, results]);
  const pageCount = Math.ceil(filteredResults.length / PAGE_SIZE);
  const visibleResults = filteredResults.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE);

  return (
    <section className="batch-workspace" aria-labelledby="batch-title">
      <header className="tool-intro">
        <p className="eyebrow">Batch review studio · Upload · Track · Export</p>
        <h1 id="batch-title">A whole stack<br /><em>of reviews.</em></h1>
        <p className="lead">Analyze a CSV in batches with live progress, inspect the result distribution, filter rows, and export a spreadsheet-ready report.</p>
      </header>

      <section className="card batch-upload-card" aria-labelledby="batch-upload-title">
        <div className="tool-section-heading"><div><p className="panel-kicker">01 · CSV INPUT</p><h2 id="batch-upload-title">Choose your file</h2></div><a href="/api/sample-batch.csv" download>Download sample CSV <span aria-hidden="true">↗</span></a></div>
        <p className="muted">Required header: <code>text</code>. Up to 5,000 rows and 10 MB with the default server configuration. Your file is sent to this app’s analysis API.</p>
        <div className="batch-file-row">
          <label className="btn btn-secondary batch-file-label" htmlFor="batch-file">{file ? 'Choose another CSV' : 'Choose CSV file'}</label>
          <input id="batch-file" type="file" accept=".csv,text/csv" onChange={(event) => selectFile(event.target.files?.[0] || null)} disabled={loading} />
          <span className="batch-file-name" aria-live="polite">{file ? `${file.name} · ${(file.size / (1024 * 1024)).toFixed(2)} MB` : 'No file selected'}</span>
          {!loading ? (
            <button className="btn btn-primary" type="button" onClick={analyzeFile} disabled={!file}>Analyze CSV</button>
          ) : (
            <button className="btn btn-secondary" type="button" onClick={cancelAnalysis}>Cancel</button>
          )}
        </div>
        {(loading || progress) && (
          <div className="batch-progress" role="group" aria-label="Batch analysis progress">
            <div className="batch-progress__track" aria-hidden="true">
              <span className={loading ? 'is-indeterminate' : ''} style={loading ? undefined : { width: '100%' }} />
            </div>
            <p role="status" aria-live="polite">{status || 'Ready.'}</p>
          </div>
        )}
        {error && <p className="tool-error" role="alert">{error}</p>}
        {!loading && !progress && status && <p className="tool-status" role="status">{status}</p>}
      </section>

      {results.length > 0 && (
        <>
          <section className="batch-summary" aria-label="Batch summary">
            <article><span>Reviews analyzed</span><strong>{results.length.toLocaleString()}</strong></article>
            <article><span>Fresh predictions</span><strong className="is-fresh">{freshCount.toLocaleString()}</strong></article>
            <article><span>Rotten predictions</span><strong className="is-rotten">{rottenCount.toLocaleString()}</strong></article>
            <article><span>Model source</span><strong className="batch-summary__model">{modelSource || '—'}</strong></article>
          </section>

          <section className="card batch-results" aria-labelledby="batch-results-title">
            <div className="tool-section-heading"><div><p className="panel-kicker">02 · RESULTS</p><h2 id="batch-results-title">Predictions</h2></div></div>
            <div className="batch-results__controls">
              <label htmlFor="batch-filter">Show</label>
              <select id="batch-filter" value={filter} onChange={(event) => { setFilter(event.target.value as SentimentFilter); setPage(0); }}>
                <option value="all">All {results.length.toLocaleString()}</option>
                <option value="fresh">Fresh {freshCount.toLocaleString()}</option>
                <option value="rotten">Rotten {rottenCount.toLocaleString()}</option>
              </select>
              <span>{filteredResults.length.toLocaleString()} rows</span>
              <button className="btn btn-secondary" type="button" onClick={() => downloadResults(results, modelSource)}>Export all as CSV</button>
            </div>
            <div className="batch-table-wrap">
              <table className="batch-table">
                <thead><tr><th scope="col">Row</th><th scope="col">Prediction</th><th scope="col">Confidence</th><th scope="col">P(Fresh)</th><th scope="col">Review excerpt</th></tr></thead>
                <tbody>
                  {visibleResults.length ? visibleResults.map((row, index) => {
                    const probability = row.probability_positive ?? (row.label === 1 ? row.confidence : 1 - row.confidence);
                    return (
                      <tr key={`${page * PAGE_SIZE + index}-${row.text.slice(0, 20)}`}>
                        <td>{(page * PAGE_SIZE + index + 1).toLocaleString()}</td>
                        <td><strong className={row.label === 1 ? 'is-fresh' : 'is-rotten'}>{row.label === 1 ? 'Fresh' : 'Rotten'}</strong></td>
                        <td>{(row.confidence * 100).toFixed(1)}%</td>
                        <td>{(probability * 100).toFixed(1)}%</td>
                        <td className="batch-table__review" title={row.text}>{preview(row.text)}</td>
                      </tr>
                    );
                  }) : <tr><td className="batch-table__empty" colSpan={5}>No results match this filter.</td></tr>}
                </tbody>
              </table>
            </div>
            {pageCount > 1 && (
              <nav className="batch-pagination" aria-label="Prediction pages">
                <button className="btn btn-secondary" type="button" onClick={() => setPage((current) => Math.max(0, current - 1))} disabled={page === 0}>Previous</button>
                <span>Page {page + 1} of {pageCount}</span>
                <button className="btn btn-secondary" type="button" onClick={() => setPage((current) => Math.min(pageCount - 1, current + 1))} disabled={page + 1 >= pageCount}>Next</button>
              </nav>
            )}
          </section>
        </>
      )}
    </section>
  );
}
