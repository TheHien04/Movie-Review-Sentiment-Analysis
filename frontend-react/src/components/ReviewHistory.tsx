import { useEffect, useState } from 'react';
import type { PredictResult } from '../api/client';

const STORAGE_KEY = 'cinesentiment.modern.review-history.v1';
const MAX_HISTORY_ITEMS = 10;

type SavedReview = {
  id: string;
  text: string;
  label: 0 | 1;
  probabilityPositive: number;
  confidence: number;
  modelSource: string;
  savedAt: string;
};

type ReviewHistoryProps = {
  current: { text: string; result: PredictResult } | null;
  onReuse: (text: string) => void;
};

function isSavedReview(value: unknown): value is SavedReview {
  if (!value || typeof value !== 'object') return false;
  const item = value as Partial<SavedReview>;
  return typeof item.id === 'string'
    && typeof item.text === 'string'
    && item.text.trim().length > 0
    && item.text.length <= 10000
    && (item.label === 0 || item.label === 1)
    && typeof item.probabilityPositive === 'number'
    && item.probabilityPositive >= 0 && item.probabilityPositive <= 1
    && typeof item.confidence === 'number'
    && item.confidence >= 0 && item.confidence <= 1
    && typeof item.modelSource === 'string'
    && typeof item.savedAt === 'string'
    && !Number.isNaN(Date.parse(item.savedAt));
}

function createId(): string {
  return typeof crypto !== 'undefined' && 'randomUUID' in crypto
    ? crypto.randomUUID()
    : `${Date.now()}-${Math.random().toString(36).slice(2)}`;
}

function positiveProbability(result: PredictResult): number {
  const value = result.probability_positive ?? (result.label === 1 ? result.confidence : 1 - result.confidence);
  return Number.isFinite(value) ? Math.max(0, Math.min(1, value)) : 0;
}

function formatSavedAt(value: string): string {
  return new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(value));
}

function excerpt(value: string): string {
  const normalized = value.replace(/\s+/g, ' ').trim();
  return normalized.length > 150 ? `${normalized.slice(0, 150)}…` : normalized;
}

export default function ReviewHistory({ current, onReuse }: ReviewHistoryProps) {
  const [items, setItems] = useState<SavedReview[]>([]);
  const [ready, setReady] = useState(false);
  const [message, setMessage] = useState('');
  const [storageError, setStorageError] = useState('');

  useEffect(() => {
    try {
      const raw = window.localStorage.getItem(STORAGE_KEY);
      if (raw) {
        const parsed: unknown = JSON.parse(raw);
        if (Array.isArray(parsed)) setItems(parsed.filter(isSavedReview).slice(0, MAX_HISTORY_ITEMS));
      }
    } catch {
      setStorageError('This browser could not read saved history. You can still analyze reviews without saving them.');
    } finally {
      setReady(true);
    }
  }, []);

  function persist(next: SavedReview[], successMessage: string): boolean {
    try {
      window.localStorage.setItem(STORAGE_KEY, JSON.stringify(next));
      setItems(next);
      setStorageError('');
      setMessage(successMessage);
      return true;
    } catch {
      setStorageError('This browser could not save local history. Check available storage or continue without saving.');
      setMessage('');
      return false;
    }
  }

  function saveCurrent() {
    if (!current) return;
    const existing = items.find((item) => item.text === current.text);
    const entry: SavedReview = {
      id: existing?.id || createId(),
      text: current.text,
      label: current.result.label === 1 ? 1 : 0,
      probabilityPositive: positiveProbability(current.result),
      confidence: Number.isFinite(current.result.confidence) ? Math.max(0, Math.min(1, current.result.confidence)) : 0,
      modelSource: current.result.model_source || 'unknown',
      savedAt: new Date().toISOString(),
    };
    const next = [entry, ...items.filter((item) => item.id !== entry.id)].slice(0, MAX_HISTORY_ITEMS);
    persist(next, existing ? 'Saved result updated on this device.' : 'Review saved on this device.');
  }

  function removeItem(item: SavedReview) {
    if (!window.confirm('Remove this saved review from this browser?')) return;
    const next = items.filter((saved) => saved.id !== item.id);
    persist(next, 'Saved review removed.');
  }

  function clearHistory() {
    if (!window.confirm('Clear all saved review history from this browser? This cannot be undone.')) return;
    persist([], 'Saved review history cleared.');
  }

  const currentIsSaved = Boolean(current && items.some((item) => (
    item.text === current.text
    && item.label === current.result.label
    && item.modelSource === (current.result.model_source || 'unknown')
    && Math.abs(item.probabilityPositive - positiveProbability(current.result)) < 1e-6
  )));

  return (
    <section className="card review-history" aria-labelledby="review-history-title">
      <header className="review-history__header">
        <div>
          <p className="panel-kicker">ON THIS DEVICE · {items.length}/{MAX_HISTORY_ITEMS}</p>
          <h2 id="review-history-title">Review history</h2>
          <p className="muted">Saved only when you choose. This history stays in this browser and is not uploaded to the analysis API.</p>
        </div>
        {current && ready && (
          <button className="btn btn-secondary review-history__save" type="button" onClick={saveCurrent} disabled={currentIsSaved}>
            {currentIsSaved ? 'Saved on this device' : 'Save this result'}
          </button>
        )}
      </header>

      {storageError && <p className="review-history__notice is-error" role="alert">{storageError}</p>}
      {message && <p className="review-history__notice" role="status" aria-live="polite">{message}</p>}
      {!ready ? <p className="review-history__empty">Loading saved reviews…</p> : items.length ? (
        <>
          <ul className="review-history__list">
            {items.map((item) => (
              <li className="review-history__item" key={item.id}>
                <div className="review-history__content">
                  <div className="review-history__meta">
                    <strong className={item.label === 1 ? 'is-fresh' : 'is-rotten'}>{item.label === 1 ? 'Fresh' : 'Rotten'}</strong>
                    <span>P(Fresh) {(item.probabilityPositive * 100).toFixed(1)}%</span>
                    <time dateTime={item.savedAt}>{formatSavedAt(item.savedAt)}</time>
                  </div>
                  <p>{excerpt(item.text)}</p>
                  <small>Model · {item.modelSource}</small>
                </div>
                <div className="review-history__actions">
                  <button className="btn btn-secondary" type="button" onClick={() => onReuse(item.text)}>Use this review</button>
                  <button className="review-history__remove" type="button" onClick={() => removeItem(item)} aria-label={`Remove saved review: ${excerpt(item.text)}`}>
                    Remove
                  </button>
                </div>
              </li>
            ))}
          </ul>
          <button className="review-history__clear" type="button" onClick={clearHistory}>Clear history</button>
        </>
      ) : (
        <p className="review-history__empty">No saved reviews yet. Analyze a review, then choose “Save this result” to keep it here.</p>
      )}
    </section>
  );
}
