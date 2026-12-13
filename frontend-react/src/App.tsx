import { useEffect, useState } from 'react';
import { Link, NavLink, Route, Routes } from 'react-router-dom';
import BatchPage from './pages/BatchPage';
import AnalyzePage from './pages/AnalyzePage';
import ComparePage from './pages/ComparePage';
import DeveloperPage from './pages/DeveloperPage';
import HomePage from './pages/HomePage';
import StatsPage from './pages/StatsPage';
import WorkspacePage from './pages/WorkspacePage';

export default function App() {
  const [theme, setTheme] = useState<'dark' | 'light'>(() =>
    document.documentElement.dataset.theme === 'light' ? 'light' : 'dark'
  );

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    try {
      localStorage.setItem('theme', theme);
    } catch {
      // Keep the in-memory theme when storage is unavailable.
    }
  }, [theme]);

  return (
    <div className="app-shell">
      <a className="skip-link" href="#modern-main">Skip to content</a>
      <header className="top-nav">
        <Link to="/" className="brand" aria-label="CineSentiment home">
          <img src="/assets/cinesentiment-mascot.svg" alt="" width="38" height="38" />
          <span className="brand__copy">
            <span className="brand__name">CineSentiment</span>
            <span className="brand-tag">Movie review intelligence</span>
          </span>
        </Link>
        <nav aria-label="Main navigation">
          <NavLink to="/" end>Home</NavLink>
          <NavLink to="/workspace" className="nav-workspace">Full workspace</NavLink>
          <NavLink to="/analyze" className="nav-primary">Analyze</NavLink>
          <NavLink to="/batch">Batch</NavLink>
          <NavLink to="/compare">Compare</NavLink>
          <NavLink to="/stats">Model research</NavLink>
          <NavLink to="/developer">API</NavLink>
        </nav>
        <button
          className="theme-toggle-modern"
          type="button"
          aria-label={theme === 'dark' ? 'Switch to light theme' : 'Switch to dark theme'}
          title={theme === 'dark' ? 'Switch to light theme' : 'Switch to dark theme'}
          onClick={() => setTheme((value) => value === 'dark' ? 'light' : 'dark')}
        >
          <span aria-hidden="true">{theme === 'dark' ? '☼' : '☾'}</span>
        </button>
      </header>
      <main id="modern-main" className="main-content" tabIndex={-1}>
        <Routes>
          <Route path="/" element={<HomePage />} />
          <Route path="/workspace" element={<WorkspacePage />} />
          <Route path="/analyze" element={<AnalyzePage />} />
          <Route path="/batch" element={<BatchPage />} />
          <Route path="/compare" element={<ComparePage />} />
          <Route path="/developer" element={<DeveloperPage />} />
          <Route path="/stats" element={<StatsPage />} />
          <Route path="*" element={<NotFoundPage />} />
        </Routes>
      </main>
      <footer className="modern-footer">
        <small>CineSentiment · Movie review analysis and model research · <a href="/privacy.html">Privacy</a></small>
      </footer>
    </div>
  );
}

function NotFoundPage() {
  return (
    <section className="card not-found-page" aria-labelledby="not-found-title">
      <p className="eyebrow">Page not found</p>
      <h1 id="not-found-title">This scene is missing.</h1>
      <p className="lead">The link may be outdated. Return to the CineSentiment home page and choose a workspace tool.</p>
      <Link className="btn btn-primary" to="/">Back home</Link>
    </section>
  );
}
