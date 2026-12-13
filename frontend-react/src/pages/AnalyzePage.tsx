import { FormEvent, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { predict, type PredictResult } from '../api/client';
import HumanReviewFeedback from '../components/HumanReviewFeedback';
import ReviewLab from '../components/ReviewLab';
import ReviewHistory from '../components/ReviewHistory';
import VoiceInput from '../components/VoiceInput';
import '../styles/review-lab.css';

const samples = [
  { label: 'Positive sample', text: 'A patient story, vivid performances, and a final scene that stays with you.' },
  { label: 'Critical sample', text: 'The story loses momentum, the dialogue feels flat, and the final act drags.' },
];

export default function AnalyzePage() {
  const reviewInputRef = useRef<HTMLTextAreaElement>(null);
  const [text, setText] = useState('');
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState<PredictResult | null>(null);
  const [resultText, setResultText] = useState('');
  const [error, setError] = useState('');
  const [threshold, setThreshold] = useState(0.5);
  const [showReviewLab, setShowReviewLab] = useState(false);
  const [voiceListening, setVoiceListening] = useState(false);

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    const review = text.trim();
    if (!review) return;
    setLoading(true);
    setError('');
    setResult(null);
    setResultText('');
    setShowReviewLab(false);
    setThreshold(0.5);
    try {
      setResult(await predict(review));
      setResultText(review);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'The review could not be analyzed.');
    } finally {
      setLoading(false);
    }
  }

  function updateReview(value: string) {
    setText(value);
    setResult(null);
    setResultText('');
    setError('');
    setShowReviewLab(false);
  }

  function clearReview() {
    updateReview('');
    setThreshold(0.5);
  }

  function reuseReview(review: string) {
    updateReview(review);
    reviewInputRef.current?.focus();
  }

  const probabilityPositive = result
    ? result.probability_positive ?? (result.label === 1 ? result.confidence : 1 - result.confidence)
    : 0;
  const simulatedLabel = result ? (probabilityPositive >= threshold ? 1 : 0) : null;
  const thresholdPercent = Math.round(threshold * 100);

  return (
    <section className="analyze-workspace" aria-labelledby="analyze-title">
      <header className="analyze-intro">
        <p className="eyebrow">Review studio · Write · Inspect · Learn</p>
        <h1 id="analyze-title">Read between<br /><em>the lines.</em></h1>
        <p className="lead">Classify a review, explore how its probability responds to a decision threshold, then inspect sentence and word-level signals.</p>
      </header>

      <div className="analyze-layout">
        <section className="card analyze-card" aria-labelledby="review-input-title">
          <div className="analyze-card__heading">
            <div><p className="panel-kicker">01 · INPUT</p><h2 id="review-input-title">Your review</h2></div>
            <span className="input-limit">Max 10,000 characters</span>
          </div>
          <p className="muted">The classifier estimates Rotten or Fresh sentiment from review text. It does not rate the movie itself.</p>
          <form className="form-stack" onSubmit={onSubmit}>
            <label htmlFor="review">Review text</label>
            <textarea
              ref={reviewInputRef}
              id="review"
              rows={8}
              value={text}
              onChange={(event) => updateReview(event.target.value)}
              placeholder="Paste a movie review…"
              maxLength={10000}
              disabled={loading || voiceListening}
            />
            <VoiceInput
              value={text}
              onChange={updateReview}
              onRecordingChange={setVoiceListening}
              disabled={loading}
            />
            <div className="form-meta"><span>{text.length.toLocaleString()} / 10,000 characters</span><span>Sent to this app’s analysis API when submitted.</span></div>
            <div className="sample-row" aria-label="Example reviews">
              <span className="sample-row__label">Try a sample</span>
              {samples.map((sample) => (
                <button key={sample.label} className="sample-button" type="button" disabled={loading || voiceListening} onClick={() => updateReview(sample.text)}>
                  {sample.label}
                </button>
              ))}
            </div>
            <div className="cta-row">
              <button type="submit" className="btn btn-primary" disabled={loading || voiceListening || !text.trim()}>
                {loading ? 'Analyzing review…' : 'Analyze review'}
              </button>
              <button type="button" className="btn btn-secondary" onClick={clearReview} disabled={loading || voiceListening || (!text && !result && !error)}>
                Clear
              </button>
            </div>
          </form>
          {error && <p className="error analyze-error" role="alert">{error}</p>}
        </section>

        <section className="card prediction-card" aria-labelledby="prediction-title" aria-live="polite" aria-busy={loading}>
          <div className="analyze-card__heading">
            <div><p className="panel-kicker">02 · FIRST-PASS RESULT</p><h2 id="prediction-title">Sentiment signal</h2></div>
            <span className={`prediction-status${result ? ' is-ready' : loading ? ' is-loading' : ''}`}>{result ? 'READY' : loading ? 'RUNNING' : 'WAITING'}</span>
          </div>
          {!result && !loading && <div className="prediction-empty"><span aria-hidden="true">CS</span><p>Your prediction and threshold explorer will appear here.</p></div>}
          {loading && <p className="prediction-loading" role="status">Scoring the review with the local sentiment model…</p>}
          {result && (
            <div className="prediction-result">
              <div className={`verdict-tile ${result.label === 1 ? 'is-fresh' : 'is-rotten'}`}>
                <span>MODEL DEFAULT · 0.50 CUTOFF</span>
                <strong>{result.label === 1 ? 'Fresh' : 'Rotten'}</strong>
                <small>{(result.confidence * 100).toFixed(1)}% confidence for the predicted class</small>
              </div>

              <div className="probability-summary">
                <div><span>Probability Fresh</span><strong>{(probabilityPositive * 100).toFixed(1)}%</strong></div>
                <div className="probability-track" role="img" aria-label={`Probability Fresh ${(probabilityPositive * 100).toFixed(1)} percent`}>
                  <span style={{ width: `${probabilityPositive * 100}%` }} />
                </div>
                <div className="probability-axis" aria-hidden="true"><span>0% Rotten</span><span>50%</span><span>100% Fresh</span></div>
              </div>

              <section className="threshold-lab" aria-labelledby="threshold-title">
                <div className="threshold-lab__heading"><div><p className="panel-kicker">WHAT-IF EXPLORER</p><h3 id="threshold-title">Try a different cutoff</h3></div><output htmlFor="decision-threshold">{threshold.toFixed(2)}</output></div>
                <label className="sr-only" htmlFor="decision-threshold">Hypothetical Fresh classification threshold</label>
                <input
                  id="decision-threshold"
                  type="range"
                  min="0.10"
                  max="0.90"
                  step="0.01"
                  value={threshold}
                  onChange={(event) => setThreshold(Number(event.target.value))}
                />
                <div className="threshold-lab__result">
                  <span>At a {thresholdPercent}% cutoff, this review becomes</span>
                  <strong className={simulatedLabel === 1 ? 'is-fresh' : 'is-rotten'}>{simulatedLabel === 1 ? 'Fresh' : 'Rotten'}</strong>
                </div>
                <p className="threshold-lab__note">This is a single-review simulation based on the same probability. It does not change the model’s original 0.50 result or estimate aggregate precision and recall.</p>
                <Link to="/stats">See measured threshold trade-offs on validation <span aria-hidden="true">↗</span></Link>
              </section>

              <div className="prediction-meta">
                <span>Model · {result.model_source || '—'}</span>
                {result.language && <span>Detected language · {result.language}</span>}
              </div>
              <button className="btn btn-primary review-lab-trigger" type="button" onClick={() => setShowReviewLab((open) => !open)}>
                {showReviewLab ? 'Close Review Lab' : 'Explore sentence & word signals'}
              </button>
            </div>
          )}
        </section>
      </div>

      {showReviewLab && result && <ReviewLab text={resultText} onClose={() => setShowReviewLab(false)} />}
      {result && resultText ? <HumanReviewFeedback text={resultText} result={result} /> : null}
      <ReviewHistory current={result && resultText ? { text: resultText, result } : null} onReuse={reuseReview} />
    </section>
  );
}
