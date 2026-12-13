import { useEffect, useState } from 'react';
import { fetchHealth, fetchStatsReport } from '../api/client';
import type { EvaluationReport } from '../types/evaluation';

export type ProductHealth = {
  modelSource: string;
  version: string;
  ready: boolean | null;
};

export type ProductOverview = {
  health: ProductHealth;
  report: EvaluationReport | null;
  reportStatus: 'loading' | 'ready' | 'unavailable';
};

const initialOverview: ProductOverview = {
  health: { modelSource: 'Checking model status…', version: '', ready: null },
  report: null,
  reportStatus: 'loading',
};

export function useProductOverview(): ProductOverview {
  const [overview, setOverview] = useState(initialOverview);

  useEffect(() => {
    const controller = new AbortController();

    fetchHealth(controller.signal).then((data) => {
      if (controller.signal.aborted) return;
      setOverview((current) => ({
        ...current,
        health: { modelSource: data.model_source, version: data.version, ready: data.inference_ready },
      }));
    }).catch(() => {
      if (controller.signal.aborted) return;
      setOverview((current) => ({
        ...current,
        health: { modelSource: 'Analysis service unavailable', version: '', ready: false },
      }));
    });

    fetchStatsReport(controller.signal).then((report) => {
      if (controller.signal.aborted) return;
      setOverview((current) => ({ ...current, report, reportStatus: 'ready' }));
    }).catch(() => {
      if (controller.signal.aborted) return;
      setOverview((current) => ({ ...current, reportStatus: 'unavailable' }));
    });

    return () => controller.abort();
  }, []);

  return overview;
}
