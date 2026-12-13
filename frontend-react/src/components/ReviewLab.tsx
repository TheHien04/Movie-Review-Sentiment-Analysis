import { Fragment, useEffect, useState } from 'react';
import { analyzeReviewDeeply, type ReviewDeepDive, type TokenAttribution } from '../api/client';

function tokenClass(score: number): string {
  if (score >= 0.35) return 'review-token is-support is-strong';
  if (score > 0.05) return 'review-token is-support';
  if (score <= -0.35) return 'review-token is-opposition is-strong';
  if (score < -0.05) return 'review-token is-opposition';
  return 'review-token is-neutral';
}

function renderAttributedText(text: string, tokens: TokenAttribution[]) {
  const output = [];
  let cursor = 0;
  const ordered = tokens
    .filter((token) => Number.isFinite(token.char_start) && Number.isFinite(token.char_end))
    .slice()
    .sort((a, b) => a.char_start - b.char_start || a.char_end - b.char_end);

  ordered.forEach((token, index) => {
    const start = Math.max(cursor, Math.min(text.length, token.char_start));
    const end = Math.max(start, Math.min(text.length, token.char_end));
    if (start > cursor) output.push(text.slice(cursor, start));
    if (end > start) {
      const direction = token.score > 0.05
        ? 'supports the explained class'
        : token.score < -0.05
          ? 'opposes the explained class'
          : 'has a small attribution score';
      output.push(
        <mark
          className={tokenClass(token.score)}
          key={`${token.char_start}-${token.char_end}-${index}`}
          title={`Normalized attribution ${token.score.toFixed(2)} · ${direction}`}
          aria-label={`${text.slice(start, end)}: normalized attribution ${token.score.toFixed(2)}, ${direction}`}
        >
          {text.slice(start, end)}
        </mark>,
      );
      cursor = end;
    }
  });
  if (cursor < text.length) output.push(text.slice(cursor));
  return output.map((part, index) => <Fragment key={index}>{part}</Fragment>);
}

export default function ReviewLab({ text, onClose }: { text: string; onClose: () => void }) {
  const [data, setData] = useState<ReviewDeepDive | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError('');
    analyzeReviewDeeply(text, controller.signal)
      .then((result) => setData(result))
      .catch((reason: unknown) => {
        if (!controller.signal.aborted) {
          setError(reason instanceof Error ? reason.message : 'Could not generate the review signals.');
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [text]);

  const aspects = data?.aspects?.aspects || [];
  const arc = data?.arc || [];
  const explanation = data?.explanation;

  return (
    <section className="review-lab" aria-labelledby="review-lab-title">
      <header className="review-lab__header">
        <div>
          <p className="review-lab__eyebrow">SECOND PASS · MODEL SIGNALS</p>
          <h3 id="review-lab-title">Inside this review</h3>
          <p className="review-lab__intro">Explore sentence tone, mentioned review themes, and token-level attribution estimates.</p>
        </div>
        <button className="review-lab__close" type="button" onClick={onClose} aria-label="Close review lab">×</button>
      </header>

      {loading && <p className="review-lab__status" role="status">Computing the deeper review signals…</p>}
      {error && <div className="review-lab__error" role="alert"><p>{error}</p><small>The first-pass sentiment result is still available above.</small></div>}

      {data && !loading && (
        <div className="review-lab__grid">
          <article className="review-lab__section">
            <div className="review-lab__section-heading"><div><span>01</span><h4>Sentence tone arc</h4></div><small>{arc.length} sentences</small></div>
            {arc.length ? (
              <ol className="tone-arc-list">
                {arc.map((sentence, index) => {
                  const positive = Math.max(0, Math.min(1, sentence.probability_positive ?? 0));
                  const fresh = sentence.label === 1;
                  return (
                    <li className="tone-arc-row" key={`${index}-${sentence.text.slice(0, 16)}`}>
                      <div className="tone-arc-row__meta"><span>PART {String(index + 1).padStart(2, '0')}</span><strong className={fresh ? 'is-fresh' : 'is-rotten'}>{fresh ? 'Fresh' : 'Rotten'}</strong></div>
                      <div className="tone-arc-track" role="img" aria-label={`Sentence ${index + 1}: ${fresh ? 'Fresh' : 'Rotten'}, ${Math.round(positive * 100)} percent positive probability`}>
                        <span style={{ width: `${positive * 100}%` }} />
                        <i aria-hidden="true" />
                      </div>
                      <p>“{sentence.text}”</p>
                    </li>
                  );
                })}
              </ol>
            ) : <p className="review-lab__empty">{data.arc_summary?.note || 'Add a few sentences to inspect the review’s tone progression.'}</p>}
            <p className="review-lab__fineprint">Sentence-level predictions can differ from the whole-review result because each sentence is scored separately.</p>
          </article>

          <article className="review-lab__section">
            <div className="review-lab__section-heading"><div><span>02</span><h4>Review themes</h4></div><small>{Math.round((data.aspects?.coverage || 0) * 100)}% theme coverage</small></div>
            {aspects.length ? (
              <>
                <p className="review-lab__method">Theme detection: <strong>{data.aspects?.method || 'keyword-based'}</strong> · sentiment is aggregated from matched sentences.</p>
                <ul className="aspect-signal-list">
                  {aspects.map((aspect) => {
                    const freshRatio = Math.max(0, Math.min(1, aspect.fresh_ratio));
                    return (
                      <li className="aspect-signal" key={aspect.id}>
                        <div className="aspect-signal__heading"><strong>{aspect.label}</strong><span>{aspect.mentions} matched {aspect.mentions === 1 ? 'sentence' : 'sentences'}</span></div>
                        <div className="aspect-signal__track" role="img" aria-label={`${aspect.label}: ${Math.round(freshRatio * 100)} percent of matched sentences classified Fresh`}>
                          <span style={{ width: `${freshRatio * 100}%` }} />
                          <i aria-hidden="true" />
                        </div>
                        <div className="aspect-signal__foot"><span>{Math.round(freshRatio * 100)}% Fresh-labeled</span><span>Mean P(Fresh) {(aspect.probability_positive * 100).toFixed(1)}%</span></div>
                        {aspect.sample && <blockquote>“{aspect.sample}”</blockquote>}
                      </li>
                    );
                  })}
                </ul>
              </>
            ) : <p className="review-lab__empty">{data.aspects?.note || 'No configured review themes were detected in this text.'}</p>}
            <p className="review-lab__fineprint">Theme tagging is exploratory and has no separate held-out aspect benchmark in this report.</p>
          </article>

          <article className="review-lab__section review-lab__section--wide">
            <div className="review-lab__section-heading"><div><span>03</span><h4>Token attribution</h4></div><small>{explanation?.method?.replace(/_/g, ' ') || 'Unavailable'}</small></div>
            {explanation?.tokens?.length ? (
              <>
                <p className="review-lab__method">Input × gradient estimates which tokens support or oppose the explained class, <strong>{explanation.label === 1 ? 'Fresh' : 'Rotten'}</strong>. It is a local attribution signal, not a causal explanation.</p>
                <div className="attribution-legend"><span><i className="is-support" />Supports explained class</span><span><i className="is-opposition" />Opposes explained class</span></div>
                <p className="attribution-text">{renderAttributedText(explanation.text || text, explanation.tokens)}</p>
              </>
            ) : <p className="review-lab__empty">Token attributions are not available for this response.</p>}
          </article>
        </div>
      )}
    </section>
  );
}
