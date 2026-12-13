import { Link } from 'react-router-dom';
import { formatCount, formatPercent } from '../types/evaluation';
import { useProductOverview } from '../hooks/useProductOverview';
import '../styles/workspace.css';

const tools = [
  { number: '01', label: 'ANALYZE', title: 'Read a review', description: 'Classify a review, inspect its probability, and explore sentence and word signals.', to: '/analyze', action: 'Open review studio' },
  { number: '02', label: 'BATCH', title: 'Screen a CSV', description: 'Stream predictions, filter the results, and export a spreadsheet-ready report.', to: '/batch', action: 'Open batch studio' },
  { number: '03', label: 'COMPARE', title: 'Compare perspectives', description: 'Run two reviews through the same model and compare their sentiment signals.', to: '/compare', action: 'Open comparison' },
  { number: '04', label: 'MODEL RESEARCH', title: 'Inspect the evidence', description: 'Review held-out metrics, uncertainty, class errors, and evaluation details.', to: '/stats', action: 'Open model research' },
];

export default function WorkspacePage() {
  const { health, report, reportStatus } = useProductOverview();

  const test = report?.splits?.test;
  const metrics = test?.metrics;
  const benchmark = [
    { label: 'Accuracy', value: metrics?.accuracy },
    { label: 'F1 score', value: metrics?.f1 },
    { label: 'ROC-AUC', value: metrics?.roc_auc },
  ];

  return (
    <div className="workspace-page">
      <header className="workspace-heading">
        <div>
          <p className="eyebrow">CineSentiment · Workspace overview</p>
          <h1>Your review<br /><em>intelligence desk.</em></h1>
          <p className="lead">Choose a focused tool, or return to the story-led home page whenever you want a lighter introduction.</p>
        </div>
        <div className="workspace-mode-card">
          <span className="workspace-mode-card__label">HOME VIEW</span>
          <strong>Full workspace</strong>
          <Link to="/">Switch to landing home <span aria-hidden="true">↗</span></Link>
        </div>
      </header>

      <section className="workspace-status" aria-label="Model service status">
        <span className={`workspace-status__dot${health.ready === true ? ' is-ready' : health.ready === false ? ' is-error' : ''}`} aria-hidden="true" />
        <div className="workspace-status__copy" role="status" aria-live="polite">
          <span className="workspace-status__label">MODEL SERVICE</span>
          <strong>{health.ready === true ? 'Ready for analysis' : health.ready === false ? 'Service unavailable' : 'Checking status'}</strong>
          <small>{health.modelSource}{health.version ? ` · v${health.version}` : ''}</small>
        </div>
        <Link className="btn btn-primary" to="/analyze">Start an analysis <span aria-hidden="true">↗</span></Link>
      </section>

      <section className="workspace-tools" aria-labelledby="workspace-tools-title">
        <div className="workspace-section-heading">
          <div><p className="eyebrow">Choose a workflow</p><h2 id="workspace-tools-title">Everything in one place.</h2></div>
          <p>Each tool uses the same CineSentiment model service.</p>
        </div>
        <div className="workspace-tool-grid">
          {tools.map((tool) => (
            <Link className="workspace-tool" to={tool.to} key={tool.number}>
              <span className="workspace-tool__top"><span>{tool.number} / {tool.label}</span><span aria-hidden="true">↗</span></span>
              <h3>{tool.title}</h3>
              <p>{tool.description}</p>
              <span className="workspace-tool__action">{tool.action}</span>
            </Link>
          ))}
        </div>
      </section>

      <section className="workspace-evidence card" aria-labelledby="workspace-evidence-title">
        <div className="workspace-section-heading">
          <div><p className="eyebrow">Measured results</p><h2 id="workspace-evidence-title">Model snapshot.</h2></div>
          <Link to="/stats">View full evaluation <span aria-hidden="true">↗</span></Link>
        </div>
        {metrics ? (
          <div className="workspace-metrics">
            {benchmark.map((metric) => (
              <article className="workspace-metric" key={metric.label}>
                <span>{metric.label}</span><strong>{formatPercent(metric.value)}</strong>
                <small>Held-out IMDb test split</small>
              </article>
            ))}
            <article className="workspace-metric workspace-metric--samples">
              <span>Test sample</span><strong>{formatCount(test?.n_samples)}</strong>
              <small>Reviews in the measured split</small>
            </article>
          </div>
        ) : (
          <p className="workspace-evidence__message" role="status">
            {reportStatus === 'loading' ? 'Loading the measured evaluation summary…' : 'Evaluation data is unavailable. Open model research for report details.'}
          </p>
        )}
        <p className="workspace-evidence__note">Evaluation results describe this held-out dataset and do not guarantee performance on other review sources.</p>
      </section>

      <div className="workspace-bottom-links">
        <div><span className="workspace-mode-card__label">FOR DEVELOPERS</span><strong>Build with the API</strong><p>Explore integration instructions, keys, and API documentation.</p></div>
        <Link className="btn btn-secondary" to="/developer">Open API playground <span aria-hidden="true">↗</span></Link>
      </div>
    </div>
  );
}
