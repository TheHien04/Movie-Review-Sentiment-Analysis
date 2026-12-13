export type EvaluationSplitName = 'val' | 'test';

export const primaryMetricLabels = {
  accuracy: 'Accuracy',
  f1: 'F1 score',
  precision: 'Precision',
  recall: 'Recall',
} as const;

export type PrimaryMetricName = keyof typeof primaryMetricLabels;
export type EvaluationMetricName =
  | PrimaryMetricName
  | 'roc_auc'
  | 'average_precision'
  | 'brier_score'
  | 'log_loss'
  | 'ece';
export type ProbabilityScoreName =
  | 'roc_auc'
  | 'average_precision'
  | 'brier_score'
  | 'log_loss'
  | 'ece_10_bin';
export type MetricInterval = { low: number; high: number; mean?: number };
export interface PairedScoreDifference {
  mean_diff: number;
  ci_low: number;
  ci_high: number;
  confidence_level: number;
  familywise_confidence: number;
  family_size: number;
  n_bootstrap: number;
  interval_method: string;
  higher_is_better: boolean;
}

export interface ClassifierComparison {
  paired_probability_score_difference?: Partial<
    Record<ProbabilityScoreName, PairedScoreDifference>
  >;
}

export interface EvaluationSplit {
  n_samples?: number;
  metrics?: Partial<Record<EvaluationMetricName, number>>;
  confidence_intervals?: Partial<Record<EvaluationMetricName, MetricInterval>>;
  confusion_matrix?: number[][];
  derived?: {
    balanced_accuracy?: number;
    error_rate?: number;
    specificity?: number;
    sensitivity?: number;
    n_samples?: number;
  };
}

export interface RiskCoveragePoint {
  confidence_threshold: number;
  n_retained: number;
  n_deferred: number;
  n_errors: number;
  coverage: number;
  selective_risk: number | null;
}

export interface MonitoringReference {
  n_samples: number;
  model_revision?: string;
  threshold: number;
  positive_label_rate: number;
  predicted_positive_rate: number;
  probability_positive_bins: Array<{
    lower: number;
    upper: number;
    count: number;
    share: number;
  }>;
  distribution_method: string;
}

export interface EvaluationReport {
  generated_at?: string;
  data_source?: string;
  model_source?: string;
  version?: string;
  methodology?: string;
  protocol?: {
    decision_threshold?: number;
    primary_report_split?: string;
    bootstrap?: string;
    test_used_for_selection?: boolean;
  };
  splits?: Partial<Record<EvaluationSplitName, EvaluationSplit>>;
  curves?: Partial<Record<EvaluationSplitName, {
    risk_coverage_curve?: {
      n_samples: number;
      confidence_definition: string;
      prediction_threshold: number;
      threshold_grid: string;
      interpretation: string;
      points: RiskCoveragePoint[];
    };
  }>>;
  monitoring_reference?: Partial<Record<EvaluationSplitName, MonitoringReference>>;
  hypothesis_tests?: {
    test?: {
      comparisons?: Record<string, ClassifierComparison>;
    };
  };
}

export function formatPercent(value: number | null | undefined, digits = 2): string {
  return typeof value === 'number' && Number.isFinite(value)
    ? `${(value * 100).toFixed(digits)}%`
    : '—';
}

export function formatCount(value: number | undefined): string {
  return typeof value === 'number' && Number.isFinite(value)
    ? Math.round(value).toLocaleString()
    : '—';
}

export function hasConfusionMatrix(matrix: unknown): matrix is [[number, number], [number, number]] {
  return Array.isArray(matrix)
    && matrix.length === 2
    && matrix.every((row) => Array.isArray(row)
      && row.length === 2
      && row.every((value) => typeof value === 'number' && Number.isFinite(value) && value >= 0));
}
