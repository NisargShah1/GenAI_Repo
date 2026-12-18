import hashlib
import json
import math
import re
import time
from collections import Counter, defaultdict
from pathlib import Path

from app.ai.training.base import TrainingAdapter

_TOKEN_RE = re.compile(r"[a-z0-9_]+")


def _tokenize(text: str) -> list[str]:
    return _TOKEN_RE.findall((text or "").lower())


def _load_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


class ClassifierTrainingAdapter(TrainingAdapter):
    """Lightweight CPU-friendly TF-IDF / Multinomial Naive Bayes text classifier."""
    strategy = "CLASSIFIER"

    def validate_environment(self, config: dict) -> dict:
        return {"available": True, "runtime": "python-cpu", "note": "Lightweight TF-IDF/NB classifier"}

    def validate_dataset(self, snapshot_path: str, config: dict) -> dict:
        snap_dir = Path(snapshot_path)
        train_rows = _load_jsonl(snap_dir / "train.jsonl")
        if not train_rows:
            raise ValueError("Snapshot has no training examples in train.jsonl")
        classes = {r["target"].get("category") for r in train_rows if r.get("target", {}).get("category")}
        if len(classes) < 1:
            raise ValueError("No valid category labels found in training set")
        return {"valid": True, "train_count": len(train_rows), "classes": sorted(classes)}

    def estimate_resources(self, snapshot_path: str, config: dict) -> dict:
        return {"supported": True, "estimated_ram_mb": 128, "estimated_cpu_workers": 1}

    def train(self, snapshot_path: str, output_dir: str, config: dict, progress_callback=None) -> dict:
        snap_dir = Path(snapshot_path)
        out_dir = Path(output_dir)
        out_dir.mkdir(parents=True, exist_ok=True)

        train_rows = _load_jsonl(snap_dir / "train.jsonl")
        if progress_callback:
            progress_callback(0.2, f"Loaded {len(train_rows)} training examples")

        class_doc_counts = Counter()
        class_token_counts: dict[str, Counter] = defaultdict(Counter)
        class_total_tokens = Counter()
        vocab = set()

        for row in train_rows:
            cat = str(row["target"]["category"])
            text = f"{row['input'].get('subject', '')} {row['input'].get('sender_domain', '')} {row['input'].get('body_text', '')}"
            tokens = _tokenize(text)
            class_doc_counts[cat] += 1
            for tok in tokens:
                vocab.add(tok)
                class_token_counts[cat][tok] += 1
                class_total_tokens[cat] += 1

        if progress_callback:
            progress_callback(0.7, f"Built vocabulary of {len(vocab)} tokens across {len(class_doc_counts)} classes")

        model_data = {
            "strategy": self.strategy,
            "vocab": sorted(vocab),
            "class_doc_counts": dict(class_doc_counts),
            "class_token_counts": {k: dict(v) for k, v in class_token_counts.items()},
            "class_total_tokens": dict(class_total_tokens),
            "total_docs": sum(class_doc_counts.values()),
        }
        artifact_file = out_dir / "classifier_model.json"
        artifact_file.write_text(json.dumps(model_data, indent=2), encoding="utf-8")

        if progress_callback:
            progress_callback(1.0, "Training completed")
        return {"artifact_file": str(artifact_file), "vocab_size": len(vocab), "classes": list(class_doc_counts.keys())}

    def _predict_one(self, model_data: dict, text: str) -> str:
        tokens = _tokenize(text)
        vocab_size = max(1, len(model_data["vocab"]))
        total_docs = max(1, model_data["total_docs"])
        best_cat = None
        best_score = float("-inf")

        for cat, doc_cnt in model_data["class_doc_counts"].items():
            score = math.log(doc_cnt / total_docs)
            tok_counts = model_data["class_token_counts"].get(cat, {})
            denom = model_data["class_total_tokens"].get(cat, 0) + vocab_size
            for tok in tokens:
                if tok in tok_counts or tok in model_data["vocab"]:
                    score += math.log((tok_counts.get(tok, 0) + 1) / denom)
            if score > best_score:
                best_score = score
                best_cat = cat
        return best_cat or "other"

    def evaluate(self, artifact_path: str, test_path: str, config: dict) -> dict:
        model_data = json.loads(Path(artifact_path).read_text(encoding="utf-8"))
        test_rows = _load_jsonl(Path(test_path))
        if not test_rows:
            return {"test_count": 0, "macro_f1": 0.0, "weighted_f1": 0.0, "per_class": {}, "confusion_matrix": {}}

        t0 = time.perf_counter()
        y_true = []
        y_pred = []
        confusion: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
        for row in test_rows:
            true_cat = str(row["target"]["category"])
            text = f"{row['input'].get('subject', '')} {row['input'].get('sender_domain', '')} {row['input'].get('body_text', '')}"
            pred_cat = self._predict_one(model_data, text)
            y_true.append(true_cat)
            y_pred.append(pred_cat)
            confusion[true_cat][pred_cat] += 1
        elapsed_ms = (time.perf_counter() - t0) * 1000.0

        classes = sorted(set(y_true) | set(y_pred))
        per_class = {}
        f1s = []
        weighted_sum = 0.0
        for c in classes:
            tp = sum(1 for yt, yp in zip(y_true, y_pred) if yt == c and yp == c)
            fp = sum(1 for yt, yp in zip(y_true, y_pred) if yt != c and yp == c)
            fn = sum(1 for yt, yp in zip(y_true, y_pred) if yt == c and yp != c)
            prec = tp / (tp + fp) if (tp + fp) else 0.0
            rec = tp / (tp + fn) if (tp + fn) else 0.0
            f1 = (2 * prec * rec / (prec + rec)) if (prec + rec) else 0.0
            support = sum(1 for yt in y_true if yt == c)
            per_class[c] = {"precision": round(prec, 4), "recall": round(rec, 4), "f1": round(f1, 4), "support": support}
            if support > 0:
                f1s.append(f1)
                weighted_sum += f1 * support

        macro_f1 = round(sum(f1s) / len(f1s), 4) if f1s else 0.0
        weighted_f1 = round(weighted_sum / len(y_true), 4) if y_true else 0.0
        return {
            "test_count": len(y_true),
            "macro_f1": macro_f1,
            "weighted_f1": weighted_f1,
            "latency_ms_total": round(elapsed_ms, 2),
            "per_class": per_class,
            "confusion_matrix": {k: dict(v) for k, v in confusion.items()},
        }

    def package_artifact(self, output_dir: str, config: dict) -> dict:
        artifact_file = Path(output_dir) / "classifier_model.json"
        digest = hashlib.sha256(artifact_file.read_bytes()).hexdigest()
        return {"artifact_path": str(artifact_file), "artifact_hash": digest}
