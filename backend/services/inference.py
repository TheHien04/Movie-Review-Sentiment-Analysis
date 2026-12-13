"""Model inference helpers used by API routes."""
from __future__ import annotations

import os
from typing import List, Sequence, Tuple, Union

import numpy as np

from backend.ml_core import predict_probs, prepare_texts_for_inference


def predict_with_backend(
    model,
    tokenizer,
    texts: Union[str, Sequence[str]],
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Local HF or remote backend (vLLM / Triton) via INFERENCE_BACKEND."""
    prepared_texts = prepare_texts_for_inference(texts)
    from backend.services.remote_inference import try_remote_predict

    remote = try_remote_predict(prepared_texts)
    if remote is not None:
        return remote
    return predict_sentiment(model, tokenizer, prepared_texts)


def predict_sentiment(
    model,
    tokenizer,
    texts: Union[str, Sequence[str]],
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Batch sentiment inference; returns (labels, P(pos), P(neg))."""
    if isinstance(texts, str):
        texts = [texts]
    batch_size = int(os.getenv("BATCH_SIZE", 32))
    max_length = int(
        os.getenv("MAX_SEQUENCE_LENGTH", getattr(tokenizer, "cinesentiment_max_length", 256))
    )
    default_stride = getattr(tokenizer, "cinesentiment_window_stride", 0)
    stride = int(os.getenv("INFERENCE_WINDOW_STRIDE", str(default_stride)))
    prob_pos = predict_probs(
        model,
        tokenizer,
        list(texts),
        batch_size=batch_size,
        max_length=max_length,
        stride=stride,
    )
    predictions = (prob_pos >= 0.5).astype(int)
    prob_neg = 1.0 - prob_pos
    return predictions, prob_pos, prob_neg
