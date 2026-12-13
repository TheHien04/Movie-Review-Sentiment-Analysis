import { useEffect, useState } from 'react';
import type { PredictResult } from '../api/client';
import '../styles/human-review.css';

const STORAGE_KEY = 'cinesentiment.modern.human-review-labels.v1';
const MAX_LABELS = 100;
type HumanLabel = 'rotten' | 'fresh' | 'uncertain';

type SavedLabel = {
  id: string;
  text: string;
  predictedLabel: 'Rotten' | 'Fresh';
  probabilityFresh: number;
  humanLabel: HumanLabel;
  modelSource: string;
  modelRevision?: string;
  labeledAt: string;
};

function isSavedLabel(value: unknown): value is SavedLabel {
  if (!value || typeof value !== 'object') return false;
  const item = value as Partial<SavedLabel>;
  return typeof item.id === 'string'
    && typeof item.text === 'string' && item.text.length > 0 && item.text.length <= 10000
    && (item.predictedLabel === 'Rotten' || item.predictedLabel === 'Fresh')
    && typeof item.probabilityFresh === 'number' && Number.isFinite(item.probabilityFresh)
    && item.probabilityFresh >= 0 && item.probabilityFresh <= 1
    && ['rotten', 'fresh', 'uncertain'].includes(item.humanLabel || '')
    && typeof item.modelSource === 'string'
    && (item.modelRevision === undefined || typeof item.modelRevision === 'string')
    && typeof item.labeledAt === 'string' && !Number.isNaN(Date.parse(item.labeledAt));
}

function csvCell(value: string | number): string {
  const raw = typeof value === 'string' && /^\s*[=+\-@]/.test(value) ? `'${value}` : String(value);
  return `"${raw.replace(/"/g, '""')}"`;
}

function exportLabels(items: SavedLabel[]): void {
  const columns: (keyof SavedLabel)[] = [
    'text', 'humanLabel', 'predictedLabel', 'probabilityFresh', 'modelSource', 'modelRevision', 'labeledAt',
  ];
  const csv = [
    columns.map(csvCell).join(','),
    ...items.map((item) => columns.map((key) => csvCell(item[key] ?? '')).join(',')),
  ].join('\r\n');
  const objectUrl = URL.createObjectURL(new Blob([`\uFEFF${csv}`], { type: 'text/csv;charset=utf-8' }));
  const anchor = document.createElement('a');
  anchor.href = objectUrl;
  anchor.download = 'cinesentiment-human-reviewed-labels.csv';
  anchor.click();
  window.setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
}

function createId(): string {
  return typeof crypto !== 'undefined' && 'randomUUID' in crypto
    ? crypto.randomUUID()
    : `${Date.now()}-${Math.random().toString(36).slice(2)}`;
}

export default function HumanReviewFeedback({ text, result }: { text: string; result: PredictResult }) {
  const [items, setItems] = useState<SavedLabel[]>([]);
  const [ready, setReady] = useState(false);
  const [label, setLabel] = useState<HumanLabel | ''>('');
  const [message, setMessage] = useState('');
  const [storageError, setStorageError] = useState('');

  useEffect(() => {
    try {
      const raw = window.localStorage.getItem(STORAGE_KEY);
      if (raw) {
        const parsed: unknown = JSON.parse(raw);
        if (Array.isArray(parsed)) setItems(parsed.filter(isSavedLabel).slice(0, MAX_LABELS));
      }
    } catch {
      setStorageError('This browser could not access local storage. You can still use the classifier without saving labels.');
    } finally {
      setReady(true);
    }
  }, []);

  const probabilityFresh = result.probability_positive ?? (result.label === 1 ? result.confidence : 1 - result.confidence);
  const existing = items.find((item) => item.text === text);
  const selectedLabel = label || existing?.humanLabel || '';

  useEffect(() => {
    setLabel('');
    setMessage('');
  }, [text]);

  function persist(next: SavedLabel[], status: string): boolean {
    try {
      window.localStorage.setItem(STORAGE_KEY, JSON.stringify(next));
      setItems(next);
      setStorageError('');
      setMessage(status);
      return true;
    } catch {
      setStorageError('The browser could not save this label. Export or remove older local data, then try again.');
      setMessage('');
      return false;
    }
  }

  function saveLabel() {
    const humanLabel = label || existing?.humanLabel;
    if (!humanLabel || !text.trim()) return;
    const entry: SavedLabel = {
      id: existing?.id || createId(),
      text,
      predictedLabel: result.label === 1 ? 'Fresh' : 'Rotten',
      probabilityFresh,
      humanLabel,
      modelSource: result.model_source || 'unknown',
      modelRevision: result.model_revision || 'unversioned',
      labeledAt: new Date().toISOString(),
    };
    const next = [entry, ...items.filter((item) => item.id !== entry.id)].slice(0, MAX_LABELS);
    if (persist(next, existing ? 'Human reference label updated on this device.' : 'Human reference label saved on this device.')) {
      setLabel('');
    }
  }

  function removeLabel(item: SavedLabel) {
    const next = items.filter((saved) => saved.id !== item.id);
    persist(next, 'Label removed from this device.');
  }

  function clearLabels() {
    if (!window.confirm('Clear all human-reviewed labels saved in this browser? This cannot be undone.')) return;
    persist([], 'All human-reviewed labels cleared from this device.');
  }

  const labelName: Record<HumanLabel, string> = { rotten: 'Rotten', fresh: 'Fresh', uncertain: 'Uncertain' };

  return (
    <section className="human-review-card" aria-labelledby="human-review-title">
      <header className="human-review-card__heading">
        <div>
          <p className="panel-kicker">OPTIONAL · LOCAL HUMAN REVIEW · {items.length}/{MAX_LABELS}</p>
          <h2 id="human-review-title">Add a reference label</h2>
          <p>Use a trusted human judgment to build a small review set. It stays in this browser; it is not sent to the API.</p>
        </div>
        <span className="human-review-card__badge">PRIVATE TO THIS DEVICE</span>
      </header>

      <div className="human-review-form">
        <label htmlFor="human-review-label">Human-reviewed sentiment</label>
        <div className="human-review-form__actions">
          <select id="human-review-label" value={selectedLabel} onChange={(event) => { setLabel(event.target.value as HumanLabel | ''); setMessage(''); }} disabled={!ready}>
            <option value="">Choose a reference label…</option>
            <option value="rotten">Rotten / negative</option>
            <option value="fresh">Fresh / positive</option>
            <option value="uncertain">Uncertain / needs adjudication</option>
          </select>
          <button className="btn btn-primary" type="button" disabled={!ready || !selectedLabel} onClick={saveLabel}>
            {existing ? 'Update local label' : 'Save local label'}
          </button>
        </div>
        <small>The model output is recorded separately from your label. Use “Uncertain” when the sentiment is ambiguous; do not treat the model’s own prediction as ground truth.</small>
      </div>

      {storageError ? <p className="human-review-message is-error" role="alert">{storageError}</p> : null}
      {message ? <p className="human-review-message" role="status" aria-live="polite">{message}</p> : null}

      {items.length ? (
        <div className="human-review-saved">
          <div className="human-review-saved__heading">
            <strong>{items.length} local {items.length === 1 ? 'label' : 'labels'}</strong>
            <div>
              <button type="button" className="human-review-text-button" onClick={() => exportLabels(items)}>Export labels CSV</button>
              <button type="button" className="human-review-text-button is-muted" onClick={clearLabels}>Clear local labels</button>
            </div>
          </div>
          <ul>
            {items.slice(0, 5).map((item) => (
              <li key={item.id}>
                <span className={`human-review-label-chip is-${item.humanLabel}`}>{labelName[item.humanLabel]}</span>
                <span>Model: {item.predictedLabel} · P(Fresh) {(item.probabilityFresh * 100).toFixed(1)}%</span>
                <button type="button" onClick={() => removeLabel(item)} aria-label={`Remove the ${labelName[item.humanLabel]} label for this review`}>Remove</button>
              </li>
            ))}
          </ul>
          {items.length > 5 ? <small>Showing the five most recently labeled reviews. The CSV export includes all {items.length}.</small> : null}
        </div>
      ) : (
        <p className="human-review-empty">{ready ? 'No human labels saved on this device yet.' : 'Loading local labels…'}</p>
      )}
    </section>
  );
}
