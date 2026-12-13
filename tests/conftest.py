"""Configure deterministic, offline test fixtures before the Flask app loads."""
import os
import tempfile
from pathlib import Path


def _make_local_test_model() -> Path:
    """Create a tiny local DistilBERT fixture so API tests never call the Hub."""
    import torch
    from transformers import DistilBertConfig, DistilBertForSequenceClassification
    from transformers import DistilBertTokenizerFast

    fixture_dir = Path(tempfile.mkdtemp(prefix="cinesentiment-test-model-"))
    vocab = [
        "[PAD]", "[UNK]", "[CLS]", "[SEP]", "[MASK]", "a", "the", "this",
        "movie", "film", "was", "is", "and", "with", "great", "wonderful",
        "fantastic", "amazing", "brilliant", "masterpiece", "terrible", "waste",
        "boring", "weak", "plot", "acting", "stunning", "opening", "act",
        "finale", "however", "felt", "rushed", "disappointing", "deeply", "moving",
        ".", ",", "!", "?",
    ]
    vocab_path = fixture_dir / "vocab.txt"
    vocab_path.write_text("\n".join(vocab) + "\n", encoding="utf-8")
    tokenizer = DistilBertTokenizerFast(vocab_file=str(vocab_path))
    tokenizer.model_max_length = 256

    config = DistilBertConfig(
        vocab_size=len(vocab),
        max_position_embeddings=256,
        n_layers=1,
        n_heads=2,
        dim=32,
        hidden_dim=64,
        dropout=0.0,
        attention_dropout=0.0,
        seq_classif_dropout=0.0,
        num_labels=2,
        id2label={0: "NEGATIVE", 1: "POSITIVE"},
        label2id={"NEGATIVE": 0, "POSITIVE": 1},
    )
    model = DistilBertForSequenceClassification(config)
    with torch.no_grad():
        model.classifier.weight.zero_()
        model.classifier.bias.copy_(torch.tensor([1.0, 0.0]))
    tokenizer.save_pretrained(fixture_dir)
    model.save_pretrained(fixture_dir)
    return fixture_dir


# Tests exercise response shape and request handling, not sentiment quality.
# A deterministic local fixture keeps CI fast and independent of Hugging Face.
_test_model_dir = _make_local_test_model()
_project_root = Path(__file__).resolve().parents[1]
_sample_dir = _project_root / "data" / "samples"
os.environ["FLASK_ENV"] = "development"
os.environ["SECRET_KEY"] = "test-only-secret-do-not-use-outside-tests"
# Isolate the application from a real checkpoint present in a developer workspace.
# These contract tests intentionally exercise the configured fallback model.
os.environ["MODEL_DIR"] = str(_test_model_dir / "no-local-project-weights")
os.environ["HUB_MODEL_FALLBACK"] = str(_test_model_dir)
os.environ["HUB_MODEL_MULTILINGUAL"] = ""
os.environ["TRAIN_DATA_PATH"] = str(_sample_dir / "train_small.csv")
os.environ["VAL_DATA_PATH"] = str(_sample_dir / "val_small.csv")
os.environ["TEST_DATA_PATH"] = str(_sample_dir / "test_small.csv")
os.environ["RATE_LIMIT_ENABLED"] = "False"
os.environ["CACHE_ENABLED"] = "False"
os.environ["CACHE_TYPE"] = "SimpleCache"
os.environ["INFERENCE_BACKEND"] = "local"
os.environ["WANDB_MODE"] = "disabled"
os.environ["MLFLOW_ENABLED"] = "false"
os.environ["API_KEYS_REGISTRY"] = str(_test_model_dir / "api_keys.json")
