import { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import '../styles/developer.css';

const SAMPLE_REVIEW = 'The acting is superb but the plot loses steam. Visually stunning — une réalisation magnifique.';
const CURL_EXAMPLE = [
  'curl -X POST http://127.0.0.1:8000/api/analyze \\',
  '  -H "Content-Type: application/json" \\',
  `  -d '{"text":"Great cast, weak script."}'`,
].join('\n');
type Readiness = {
  status?: string;
  inference_ready?: boolean;
  inference_message?: string;
  shared_state?: string;
  model_source?: string;
  version?: string;
  error?: string;
};

type RequestKind = 'sentiment' | 'aspects';

async function readResponse(response: Response): Promise<Record<string, unknown>> {
  const payload = await response.json().catch(() => ({ error: 'The API returned invalid JSON.' }));
  if (!response.ok) {
    const message = typeof payload.error === 'string' ? payload.error : `Request failed (HTTP ${response.status}).`;
    throw new Error(message);
  }
  return payload as Record<string, unknown>;
}

export default function DeveloperPage() {
  const [review, setReview] = useState(SAMPLE_REVIEW);
  const [readiness, setReadiness] = useState<Readiness | null>(null);
  const [healthError, setHealthError] = useState('');
  const [result, setResult] = useState<Record<string, unknown> | null>(null);
  const [requestError, setRequestError] = useState('');
  const [pending, setPending] = useState<RequestKind | null>(null);
  const [copyMessage, setCopyMessage] = useState('');
  const activeRequest = useRef<AbortController | null>(null);
  const ready = readiness?.status === 'ready' && readiness.inference_ready === true;

  useEffect(() => {
    const controller = new AbortController();
    fetch('/health/ready', { cache: 'no-store', signal: controller.signal })
      .then(async (response) => {
        const data = await response.json().catch(() => ({})) as Readiness;
        if (!response.ok || data.status !== 'ready') {
          throw new Error(data.shared_state === 'unavailable'
            ? 'Shared usage storage is unavailable.'
            : data.inference_message || data.error || 'The API is not ready.');
        }
        setReadiness(data);
      })
      .catch((reason: unknown) => {
        if (controller.signal.aborted) return;
        setHealthError(reason instanceof Error ? reason.message : 'Cannot reach the local API.');
      });
    return () => {
      controller.abort();
      const requestController = activeRequest.current;
      activeRequest.current = null;
      requestController?.abort();
    };
  }, []);

  async function runRequest(kind: RequestKind) {
    const text = review.trim();
    if (!text) {
      setRequestError('Enter a movie review before sending the request.');
      return;
    }
    activeRequest.current?.abort();
    const controller = new AbortController();
    activeRequest.current = controller;
    setPending(kind);
    setRequestError('');
    setResult(null);
    try {
      const response = await fetch(kind === 'sentiment' ? '/api/analyze' : '/api/aspects', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(kind === 'sentiment'
          ? { text, explain: false, arc: false, aspects: false }
          : { text }),
        signal: controller.signal,
      });
      setResult(await readResponse(response));
    } catch (reason) {
      if (!controller.signal.aborted) {
        setRequestError(reason instanceof Error ? reason.message : 'The request failed.');
      }
    } finally {
      if (activeRequest.current === controller) {
        activeRequest.current = null;
        setPending(null);
      }
    }
  }

  async function copyText(value: string, label: string) {
    try {
      await navigator.clipboard.writeText(value);
      setCopyMessage(`${label} copied.`);
    } catch {
      setCopyMessage('Clipboard access is unavailable in this browser.');
    }
  }

  return (
    <div className="developer-page">
      <header className="developer-intro">
        <div>
          <p className="eyebrow">Developer tools · Local API</p>
          <h1>Build with<br /><em>the signal.</em></h1>
          <p className="lead">Try the same sentiment endpoints used by the workspace, inspect JSON, and copy a local request example.</p>
        </div>
        <aside className={`developer-readiness${ready ? ' is-ready' : healthError || readiness?.inference_ready === false ? ' is-error' : ''}`} aria-live="polite">
          <span className="developer-readiness__label">SERVICE READINESS</span>
          <strong>{ready ? 'Model API ready' : healthError ? 'API unavailable' : readiness ? 'Model not ready' : 'Checking API…'}</strong>
          <small>{ready ? `v${readiness?.version || '—'} · ${readiness?.model_source || 'model source unavailable'}` : healthError || readiness?.inference_message || 'Waiting for health check'}</small>
          {healthError && <a href="/health/ready">Retry health check ↗</a>}
        </aside>
      </header>

      <section className="developer-playground card" aria-labelledby="playground-title">
        <div className="developer-section-heading">
          <div><p className="panel-kicker">01 · PLAYGROUND</p><h2 id="playground-title">Try an endpoint.</h2></div>
          <a className="developer-docs-link" href="/api/docs" target="_blank" rel="noreferrer">OpenAPI reference ↗</a>
        </div>
        <p className="muted developer-note">Local requests do not require an API key. Deployments may enable key-based access and rate limits.</p>
        <label className="developer-label" htmlFor="developer-review">Movie review</label>
        <textarea id="developer-review" value={review} maxLength={10000} onChange={(event) => setReview(event.target.value)} placeholder="Paste a movie review…" />
        <div className="developer-input-meta"><span>{review.length.toLocaleString()} / 10,000 characters</span><span>Sent to this app’s API when submitted.</span></div>
        <div className="developer-actions">
          <button className="btn btn-primary" type="button" onClick={() => runRequest('sentiment')} disabled={!ready || pending !== null || !review.trim()}>
            {pending === 'sentiment' ? 'Requesting…' : 'Run sentiment analysis'}
          </button>
          <button className="btn btn-secondary" type="button" onClick={() => runRequest('aspects')} disabled={!ready || pending !== null || !review.trim()}>
            {pending === 'aspects' ? 'Requesting…' : 'Analyze review aspects'}
          </button>
          {pending && <button className="btn btn-secondary" type="button" onClick={() => activeRequest.current?.abort()}>Cancel</button>}
        </div>
        {requestError && <p className="developer-error" role="alert">{requestError}</p>}
        <section className="developer-response" aria-labelledby="response-title" aria-busy={pending !== null}>
          <div className="developer-response__heading"><h3 id="response-title">JSON response</h3>{result && <button className="text-button" type="button" onClick={() => copyText(JSON.stringify(result, null, 2), 'JSON response')}>Copy JSON</button>}</div>
          <pre role="status" aria-live="polite">{pending ? 'Request in progress…' : result ? JSON.stringify(result, null, 2) : 'Choose an endpoint to inspect its JSON response.'}</pre>
        </section>
      </section>

      <section className="developer-quickstart card" aria-labelledby="quickstart-title">
        <div className="developer-section-heading">
          <div><p className="panel-kicker">02 · QUICK START</p><h2 id="quickstart-title">One request to begin.</h2></div>
          <Link to="/stats">Read model evaluation ↗</Link>
        </div>
        <p className="muted">This example calls the local Flask API. No third-party service receives the review.</p>
        <pre className="developer-code"><code>{CURL_EXAMPLE}</code></pre>
        <div className="developer-quickstart__footer">
          <button className="btn btn-secondary" type="button" onClick={() => copyText(CURL_EXAMPLE, 'cURL example')}>Copy cURL</button>
          <span role="status" aria-live="polite">{copyMessage || 'Same-origin request · JSON response'}</span>
        </div>
      </section>
    </div>
  );
}
