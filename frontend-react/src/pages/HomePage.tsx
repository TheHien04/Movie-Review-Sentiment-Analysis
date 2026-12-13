import { Link } from 'react-router-dom';
import { formatCount, formatPercent } from '../types/evaluation';
import { useProductOverview } from '../hooks/useProductOverview';
import '../styles/home.css';

function formatReportDate(value?: string): string {
  if (!value) return 'date unavailable';
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? 'date unavailable'
    : new Intl.DateTimeFormat(undefined, { dateStyle: 'medium' }).format(date);
}

export default function HomePage() {
  const { health, report, reportStatus } = useProductOverview();

  const test = report?.splits?.test;
  const testMetrics = test?.metrics;
  const summaryMetrics = [
    { label: 'Accuracy', value: testMetrics?.accuracy, interval: test?.confidence_intervals?.accuracy },
    { label: 'F1 score', value: testMetrics?.f1, interval: test?.confidence_intervals?.f1 },
    { label: 'ROC-AUC', value: testMetrics?.roc_auc },
  ];

  return (
    <>
      <section className="hero card" aria-labelledby="modern-home-title">
        <div className="hero__copy">
          <p className="eyebrow">A clearer read on movie reviews</p>
          <h1 id="modern-home-title">Every review has a story.<br /><em>See the feeling behind it.</em></h1>
          <p className="lead">
            Analyze a single review, process a CSV, compare two perspectives, or inspect how the model was evaluated.
          </p>
          <p className={`status-pill${health.ready === true ? ' is-ready' : health.ready === false ? ' is-error' : ''}`} role="status">
            {health.ready === null ? health.modelSource : `${health.modelSource} · ${health.ready ? 'ready' : 'not ready'}`}
          </p>
          <div className="cta-row">
            <Link className="btn btn-primary" to="/analyze">Analyze a review <span aria-hidden="true">↗</span></Link>
            <Link className="btn btn-secondary" to="/stats">Explore model results</Link>
            <Link className="btn btn-secondary home-workspace-cta" to="/workspace">Open full workspace <span aria-hidden="true">↗</span></Link>
          </div>
        </div>
        <div className="hero__art" role="img" aria-label="CineSentiment film-frame mascot">
          <img className="hero__mascot" src="/assets/cinesentiment-mascot.svg" alt="" width="150" height="150" />
        </div>
      </section>

      <section className="home-benchmark" aria-labelledby="benchmark-title">
        <div className="home-benchmark__heading">
          <div><p className="eyebrow">Measured results</p><h2 id="benchmark-title">The model, held to evidence.</h2></div>
          <Link to="/stats">Explore the research <span aria-hidden="true">↗</span></Link>
        </div>
        {testMetrics ? (
          <div className="benchmark-row">
            {summaryMetrics.map((item) => (
              <article className="benchmark-metric" key={item.label}>
                <span>{item.label}</span><strong>{formatPercent(item.value)}</strong>
                {item.interval
                  ? <small>95% CI · {formatPercent(item.interval.low)}–{formatPercent(item.interval.high)}</small>
                  : <small>Held-out test split</small>}
              </article>
            ))}
            <div className="benchmark-source">
              <span>HELD-OUT TEST SPLIT</span>
              <strong>{formatCount(test?.n_samples)} <small>reviews</small></strong>
              <small>Threshold 0.50 · report generated {formatReportDate(report?.generated_at)}</small>
            </div>
          </div>
        ) : reportStatus === 'unavailable' ? (
          <div className="benchmark-unavailable" role="status">
            <p>The evaluation report is unavailable right now.</p>
            <Link to="/stats">Open model research</Link>
          </div>
        ) : reportStatus === 'ready' ? (
          <div className="benchmark-unavailable" role="status">
            <p>The report does not include held-out test metrics.</p>
            <Link to="/stats">Open model research</Link>
          </div>
        ) : (
          <div className="benchmark-unavailable" role="status">
            <p>Loading measured test results…</p>
            <Link to="/stats">Open model research</Link>
          </div>
        )}
        <p className="benchmark-note">These are evaluation results for the held-out IMDb split; they are not a guarantee of performance on other review sources.</p>
      </section>

      <section className="workflow-section" aria-labelledby="workflow-title">
        <div className="section-heading">
          <h2 id="workflow-title">Choose your next screening.</h2>
          <p>Focused tools for reading the language of film reviews.</p>
        </div>
        <div className="workflow-grid">
          <Link className="workflow-card" to="/analyze">
            <span className="workflow-card__number">01 / ANALYZE</span>
            <h3>Read a review</h3><p>Get a Fresh or Rotten classification, voice input, and deeper text signals.</p>
            <span>Open analyzer ↗</span>
          </Link>
          <Link className="workflow-card" to="/batch">
            <span className="workflow-card__number">02 / BATCH</span>
            <h3>Screen a CSV</h3><p>Track batch progress, filter model predictions, and export results.</p>
            <span>Open batch studio ↗</span>
          </Link>
          <Link className="workflow-card" to="/compare">
            <span className="workflow-card__number">03 / COMPARE</span>
            <h3>Compare perspectives</h3><p>Put two critic takes or draft reviews side by side.</p>
            <span>Open comparison ↗</span>
          </Link>
          <Link className="workflow-card" to="/stats">
            <span className="workflow-card__number">04 / EVALUATE</span>
            <h3>Inspect model results</h3><p>Explore the evaluation report and measured test metrics.</p>
            <span>Explore research ↗</span>
          </Link>
        </div>
      </section>
    </>
  );
}
