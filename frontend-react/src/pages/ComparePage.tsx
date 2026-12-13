import { useEffect, useRef, useState } from 'react';
import { predict, type PredictResult } from '../api/client';
import '../styles/tools.css';

const samples = {
  fresh: 'A breathtaking finale, confident performances, and images that stay with you long after the credits.',
  rotten: 'The pacing drags, the dialogue feels wooden, and the final twist borrows from better films.',
  mixed: 'Visually striking and well acted, but the story never gives its characters room to breathe.',
};

type Comparison = { a: PredictResult; b: PredictResult };

function freshProbability(result: PredictResult): number {
  const probability = result.probability_positive ?? (result.label === 1 ? result.confidence : 1 - result.confidence);
  return Math.max(0, Math.min(1, probability));
}

function ReviewPanel({
  id,
  title,
  value,
  onChange,
  disabled,
  onSample,
}: {
  id: string;
  title: string;
  value: string;
  onChange: (value: string) => void;
  disabled: boolean;
  onSample: (value: string) => void;
}) {
  return (
    <section className="card compare-input-card" aria-labelledby={`${id}-title`}>
      <div className="compare-input-card__heading">
        <p className="panel-kicker">{title}</p>
        <h2 id={`${id}-title`}>Review {id.toUpperCase()}</h2>
      </div>
      <label className="sr-only" htmlFor={`${id}-text`}>Review {id.toUpperCase()} text</label>
      <textarea
        id={`${id}-text`}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        rows={8}
        maxLength={10000}
        placeholder="Paste a movie review…"
        disabled={disabled}
      />
      <div className="compare-input-card__meta"><span>{value.length.toLocaleString()} / 10,000 characters</span><span>Same classifier and 0.50 cutoff</span></div>
      <div className="compare-samples" role="group" aria-label={`Sample text for review ${id.toUpperCase()}`}>
        <button type="button" onClick={() => onSample(samples.fresh)} disabled={disabled}>Positive example</button>
        <button type="button" onClick={() => onSample(samples.rotten)} disabled={disabled}>Critical example</button>
        <button type="button" onClick={() => onSample(samples.mixed)} disabled={disabled}>Mixed example</button>
      </div>
    </section>
  );
}

function ResultCard({ title, result }: { title: string; result: PredictResult }) {
  const probability = freshProbability(result);
  const fresh = result.label === 1;
  return (
    <article className="compare-result-card" aria-label={`${title}: ${fresh ? 'Fresh' : 'Rotten'}`}>
      <div className="compare-result-card__heading">
        <span>{title}</span>
        <strong className={fresh ? 'is-fresh' : 'is-rotten'}>{fresh ? 'Fresh' : 'Rotten'}</strong>
      </div>
      <p>{(result.confidence * 100).toFixed(1)}% confidence in predicted class</p>
      <div className="compare-probability">
        <div className="compare-probability__track" role="img" aria-label={`${title}: ${(probability * 100).toFixed(1)} percent probability Fresh`}>
          <span style={{ width: `${probability * 100}%` }} />
        </div>
        <strong>P(Fresh) {(probability * 100).toFixed(1)}%</strong>
      </div>
      <small>Model · {result.model_source || '—'}</small>
    </article>
  );
}

export default function ComparePage() {
  const controllerRef = useRef<AbortController | null>(null);
  const [reviewA, setReviewA] = useState('');
  const [reviewB, setReviewB] = useState('');
  const [comparison, setComparison] = useState<Comparison | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => () => controllerRef.current?.abort(), []);

  function updateReview(side: 'a' | 'b', value: string) {
    if (side === 'a') setReviewA(value);
    else setReviewB(value);
    controllerRef.current?.abort();
    setComparison(null);
    setError('');
  }

  async function compareReviews() {
    if (!reviewA.trim() || !reviewB.trim()) {
      setError('Enter both reviews before comparing them.');
      return;
    }
    controllerRef.current?.abort();
    const controller = new AbortController();
    controllerRef.current = controller;
    setComparison(null);
    setError('');
    setLoading(true);
    try {
      const [a, b] = await Promise.all([
        predict(reviewA.trim(), controller.signal),
        predict(reviewB.trim(), controller.signal),
      ]);
      if (!controller.signal.aborted) setComparison({ a, b });
    } catch (reason) {
      if (!controller.signal.aborted) setError(reason instanceof Error ? reason.message : 'The reviews could not be compared.');
    } finally {
      if (!controller.signal.aborted) setLoading(false);
    }
  }

  function swapReviews() {
    setReviewA(reviewB);
    setReviewB(reviewA);
    controllerRef.current?.abort();
    setComparison(null);
    setError('');
  }

  function clearReviews() {
    setReviewA('');
    setReviewB('');
    controllerRef.current?.abort();
    setComparison(null);
    setError('');
  }

  const probabilityDifference = comparison
    ? (freshProbability(comparison.a) - freshProbability(comparison.b)) * 100
    : 0;

  return (
    <section className="compare-workspace" aria-labelledby="compare-title">
      <header className="tool-intro">
        <p className="eyebrow">Two reviews · One model · A measured comparison</p>
        <h1 id="compare-title">Compare the<br /><em>signals.</em></h1>
        <p className="lead">See how the same sentiment classifier scores two pieces of review text. A higher Fresh probability is a model signal, not a judgment of review quality.</p>
      </header>

      <div className="compare-input-grid">
        <ReviewPanel id="a" title="01 · FIRST REVIEW" value={reviewA} onChange={(value) => updateReview('a', value)} disabled={loading} onSample={(value) => updateReview('a', value)} />
        <ReviewPanel id="b" title="02 · SECOND REVIEW" value={reviewB} onChange={(value) => updateReview('b', value)} disabled={loading} onSample={(value) => updateReview('b', value)} />
      </div>

      <div className="compare-actions">
        <button className="btn btn-primary" type="button" onClick={compareReviews} disabled={loading}>
          {loading ? 'Scoring both reviews…' : 'Compare both reviews'}
        </button>
        <button className="btn btn-secondary" type="button" onClick={swapReviews} disabled={loading || (!reviewA && !reviewB)}>Swap</button>
        <button className="btn btn-secondary" type="button" onClick={clearReviews} disabled={loading || (!reviewA && !reviewB && !comparison && !error)}>Clear</button>
      </div>

      {error && <p className="tool-error" role="alert">{error}</p>}
      {loading && <p className="tool-status" role="status">Running two independent predictions with the same model…</p>}

      {comparison && (
        <section className="card compare-results" aria-labelledby="compare-results-title" aria-live="polite">
          <div className="tool-section-heading"><div><p className="panel-kicker">MODEL OUTPUT · 0.50 CUTOFF</p><h2 id="compare-results-title">Side-by-side results</h2></div></div>
          <div className="compare-result-grid">
            <ResultCard title="Review A" result={comparison.a} />
            <ResultCard title="Review B" result={comparison.b} />
          </div>
          <p className="compare-delta">
            {Math.abs(probabilityDifference) < 1
              ? 'The model assigns very similar Fresh probabilities to both reviews.'
              : `Review ${probabilityDifference > 0 ? 'A' : 'B'} has a ${Math.abs(probabilityDifference).toFixed(1)} percentage-point higher Fresh probability.`}
          </p>
          <p className="compare-caveat">These are two separate predictions, not a statistically tested difference or a claim about which review is better. Small score differences may not be meaningful.</p>
        </section>
      )}
    </section>
  );
}
