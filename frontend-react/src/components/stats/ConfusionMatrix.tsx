import { formatCount, formatPercent, hasConfusionMatrix } from '../../types/evaluation';

export default function ConfusionMatrix({ matrix }: { matrix?: number[][] }) {
  if (!hasConfusionMatrix(matrix)) {
    return <p className="muted" role="status">Confusion matrix data is not available in this report.</p>;
  }

  const rowLabels = ['Rotten · negative', 'Fresh · positive'];
  const colLabels = ['Rotten · negative', 'Fresh · positive'];

  return (
    <div className="matrix-wrap">
      <table className="research-matrix">
        <caption>Rows are true labels; columns are model predictions. Percentages use the corresponding true-label row.</caption>
        <thead>
          <tr><th scope="col" rowSpan={2}>True label</th><th scope="colgroup" colSpan={2}>Predicted label</th></tr>
          <tr>{colLabels.map((label) => <th scope="col" key={label}>{label}</th>)}</tr>
        </thead>
        <tbody>
          {matrix.map((row, rowIndex) => {
            const total = row.reduce((sum, value) => sum + value, 0);
            return (
              <tr key={rowLabels[rowIndex]}>
                <th scope="row">{rowLabels[rowIndex]}</th>
                {row.map((count, columnIndex) => (
                  <td className={rowIndex === columnIndex ? 'matrix-cell is-correct' : 'matrix-cell is-error'} key={colLabels[columnIndex]}>
                    <strong>{formatCount(count)}</strong>
                    <span>{formatPercent(total ? count / total : 0, 1)} of row</span>
                  </td>
                ))}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
