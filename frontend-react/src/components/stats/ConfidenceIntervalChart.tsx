import type { CSSProperties } from 'react';
import {
  formatPercent,
  primaryMetricLabels,
  type EvaluationMetricName,
  type EvaluationSplit,
} from '../../types/evaluation';

const intervalMetricLabels: Partial<Record<EvaluationMetricName, string>> = {
  ...primaryMetricLabels,
  roc_auc: 'ROC-AUC',
  average_precision: 'Average precision',
};
const metricNames = Object.keys(intervalMetricLabels) as EvaluationMetricName[];
const DOMAIN_MAX = 100;

function position(value: number, domainMin: number): number {
  return Math.max(0, Math.min(100, ((value * 100 - domainMin) / (DOMAIN_MAX - domainMin)) * 100));
}

export default function ConfidenceIntervalChart({ split }: { split: EvaluationSplit }) {
  const values = split.metrics || {};
  const intervals = split.confidence_intervals || {};
  const rows = metricNames.filter((name) => typeof values[name] === 'number' && Number.isFinite(values[name]));

  if (!rows.length) {
    return <p className="muted" role="status">Confidence interval data is not available in this report.</p>;
  }

  const bounds = rows.flatMap((name) => {
    const estimate = values[name] as number;
    const interval = intervals[name];
    return [estimate, interval?.low, interval?.high].filter((value): value is number =>
      typeof value === 'number' && Number.isFinite(value)
    );
  });
  const domainMin = Math.max(0, Math.floor((Math.min(...bounds) * 100 - 2) / 5) * 5);
  const midpoint = domainMin + (DOMAIN_MAX - domainMin) / 2;

  return (
    <figure className="interval-chart" aria-labelledby="interval-chart-title">
      <figcaption id="interval-chart-title" className="chart-heading">
        <span>Estimate with 95% bootstrap interval</span>
        <span className="chart-scale-label">Scale shown: {domainMin}–100%</span>
      </figcaption>
      <div className="interval-axis" aria-hidden="true">
        <span>{domainMin}%</span><span>{midpoint.toFixed(0)}%</span><span>100%</span>
      </div>
      <ol className="interval-rows">
        {rows.map((name) => {
          const estimate = values[name] as number;
          const interval = intervals[name];
          const low = interval && Number.isFinite(interval.low) ? interval.low : estimate;
          const high = interval && Number.isFinite(interval.high) ? interval.high : estimate;
          const start = position(Math.min(low, high), domainMin);
          const end = position(Math.max(low, high), domainMin);
          const width = Math.max(end - start, 0.8);
          return (
            <li className="interval-row" key={name}>
              <div className="interval-row__label">
                <span>{intervalMetricLabels[name]}</span>
                <strong>{formatPercent(estimate)}</strong>
              </div>
              <div
                className="interval-track"
                aria-hidden="true"
                style={{ '--interval-start': `${start}%`, '--interval-width': `${width}%`, '--interval-point': `${position(estimate, domainMin)}%` } as CSSProperties & Record<`--${string}`, string>}
              >
                <span className="interval-range" />
                <span className="interval-point" />
              </div>
              <p className="interval-row__note">
                {interval
                  ? `95% CI ${formatPercent(interval.low)}–${formatPercent(interval.high)}`
                  : 'Interval unavailable'}
              </p>
            </li>
          );
        })}
      </ol>
    </figure>
  );
}
