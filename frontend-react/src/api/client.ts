import type { EvaluationReport } from '../types/evaluation';

const API_BASE = '';

export type PredictResult = {
  label: number;
  sentiment: string;
  confidence: number;
  probability_positive?: number;
  model_source?: string;
  model_revision?: string;
  language?: string;
  language_confidence?: number;
};

export type BatchPrediction = PredictResult & { text: string };
export type BatchProgress = { processed: number; batchSize: number };
export type BatchPredictionResult = {
  results: BatchPrediction[];
  model_source: string;
};

export type TokenAttribution = {
  token: string;
  is_subword: boolean;
  score: number;
  char_start: number;
  char_end: number;
};

export type SentenceSignal = PredictResult & { text: string };

export type AspectSignal = {
  id: string;
  label: string;
  mentions: number;
  fresh_ratio: number;
  sentiment: string;
  confidence: number;
  probability_positive: number;
  sample: string;
};

export type ReviewDeepDive = {
  explanation?: {
    text: string;
    label: number;
    probability: number;
    method: string;
    tokens: TokenAttribution[];
  };
  arc?: SentenceSignal[];
  arc_summary?: { sentences?: number; fresh_count?: number; rotten_count?: number; tone_shift?: boolean; note?: string };
  aspects?: { aspects?: AspectSignal[]; coverage?: number; sentences_scanned?: number; method?: string; note?: string };
};

export type HealthResult = {
  version: string;
  inference_ready: boolean;
  model_source: string;
  model_revision?: string;
};

export type ErrorExample = {
  index: number;
  true_label: number;
  predicted_label: number;
  prob_positive: number;
  error_type: 'false_positive' | 'false_negative';
  text_preview: string;
};

export type ErrorAnalysisResult = {
  summary: {
    n_total?: number;
    n_errors?: number;
    false_positives?: number;
    false_negatives?: number;
    error_rate?: number;
    threshold?: number;
    generated_at?: string;
  };
  rows: ErrorExample[];
  counts: {
    false_positive: number;
    false_negative: number;
    total_errors: number;
    filtered_total: number;
    returned: number;
    offset: number;
    limit: number;
  };
  data_source: string;
};

export async function fetchHealth(signal?: AbortSignal): Promise<HealthResult> {
  const r = await fetch(`${API_BASE}/health`, { signal });
  if (!r.ok) throw new Error('API unavailable');
  return r.json();
}

export async function predict(text: string, signal?: AbortSignal): Promise<PredictResult> {
  const r = await fetch(`${API_BASE}/api/predict`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ text }),
    signal,
  });
  if (!r.ok) {
    const err = await r.json().catch(() => ({}));
    throw new Error((err as { error?: string }).error || `HTTP ${r.status}`);
  }
  return r.json();
}

export async function predictCsv(
  file: File,
  onProgress: (progress: BatchProgress) => void,
  signal?: AbortSignal,
): Promise<BatchPredictionResult> {
  const form = new FormData();
  form.append('file', file);
  const response = await fetch(`${API_BASE}/api/predict/stream`, { method: 'POST', body: form, signal });
  if (!response.ok) {
    const error = await response.json().catch(() => ({})) as { error?: string };
    throw new Error(error.error || `Batch analysis failed (HTTP ${response.status})`);
  }
  if (!response.body) throw new Error('This browser cannot read the batch progress stream.');

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  let complete: BatchPredictionResult | null = null;

  function readEvent(block: string) {
    const dataLine = block.split(/\r?\n/).find((line) => line.startsWith('data:'));
    if (!dataLine) return;
    let event: {
      type: string;
      done?: number;
      batch_size?: number;
      error?: string;
      results?: BatchPrediction[];
      model_source?: string;
    };
    try {
      event = JSON.parse(dataLine.slice(5).trim());
    } catch {
      throw new Error('The server returned an unreadable batch progress event.');
    }
    if (event.type === 'error') throw new Error(event.error || 'Batch analysis failed.');
    if (event.type === 'progress') {
      onProgress({ processed: event.done || 0, batchSize: event.batch_size || 0 });
    }
    if (event.type === 'complete') {
      complete = { results: event.results || [], model_source: event.model_source || 'unknown' };
    }
  }

  try {
    while (true) {
      const { done, value } = await reader.read();
      buffer += decoder.decode(value, { stream: !done });
      let boundary = buffer.search(/\r?\n\r?\n/);
      while (boundary >= 0) {
        const block = buffer.slice(0, boundary);
        const separator = buffer.slice(boundary).match(/^\r?\n\r?\n/)?.[0] || '\n\n';
        buffer = buffer.slice(boundary + separator.length);
        readEvent(block);
        boundary = buffer.search(/\r?\n\r?\n/);
      }
      if (done) break;
    }
    if (buffer.trim()) readEvent(buffer);
  } catch (reason) {
    await reader.cancel(reason).catch(() => undefined);
    throw reason;
  }
  if (!complete) throw new Error('The batch stream ended before returning results.');
  return complete;
}

export async function analyzeReviewDeeply(text: string, signal?: AbortSignal): Promise<ReviewDeepDive> {
  const r = await fetch(`${API_BASE}/api/analyze`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ text, explain: true, arc: true, aspects: true }),
    signal,
  });
  const payload = await r.json().catch(() => ({})) as ReviewDeepDive & { error?: string };
  if (!r.ok) throw new Error(payload.error || `Deep review analysis unavailable (${r.status})`);
  return payload;
}

export async function fetchStatsReport(signal?: AbortSignal): Promise<EvaluationReport> {
  const r = await fetch(`${API_BASE}/api/stats-report`, { signal });
  const payload = await r.json().catch(() => ({})) as EvaluationReport & { error?: string };
  if (!r.ok) throw new Error(payload.error || `Stats report unavailable (${r.status})`);
  return payload;
}

export async function fetchErrorAnalysis(
  limit = 500,
  offset = 0,
  signal?: AbortSignal,
): Promise<ErrorAnalysisResult> {
  const query = new URLSearchParams({ limit: String(limit), offset: String(offset) });
  const r = await fetch(`${API_BASE}/api/error-analysis?${query}`, { signal });
  const payload = await r.json().catch(() => ({})) as ErrorAnalysisResult & { error?: string };
  if (!r.ok) throw new Error(payload.error || `Error analysis unavailable (${r.status})`);
  return payload;
}
