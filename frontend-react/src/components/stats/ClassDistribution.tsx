import { formatCount, formatPercent, hasConfusionMatrix } from '../../types/evaluation';

export default function ClassDistribution({ matrix }: { matrix?: number[][] }) {
  if (!hasConfusionMatrix(matrix)) {
    return <p className="muted" role="status">Class distribution is not available in this report.</p>;
  }

  const rotten = matrix[0][0] + matrix[0][1];
  const fresh = matrix[1][0] + matrix[1][1];
  const total = rotten + fresh;
  if (!total) return <p className="muted" role="status">No labeled examples in this split.</p>;

  return (
    <div className="class-distribution">
      <div
        className="distribution-track"
        role="img"
        aria-label={`Class distribution: ${formatCount(rotten)} Rotten, ${formatCount(fresh)} Fresh`}
      >
        <span className="distribution-segment is-rotten" style={{ width: `${(rotten / total) * 100}%` }} />
        <span className="distribution-segment is-fresh" style={{ width: `${(fresh / total) * 100}%` }} />
      </div>
      <dl className="distribution-legend">
        <div><dt><i className="distribution-swatch is-rotten" aria-hidden="true" />Rotten · negative</dt><dd>{formatCount(rotten)} <span>{formatPercent(rotten / total, 1)}</span></dd></div>
        <div><dt><i className="distribution-swatch is-fresh" aria-hidden="true" />Fresh · positive</dt><dd>{formatCount(fresh)} <span>{formatPercent(fresh / total, 1)}</span></dd></div>
      </dl>
      <p className="muted">Class counts are derived from true-label rows of the confusion matrix.</p>
    </div>
  );
}
