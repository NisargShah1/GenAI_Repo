import json
import sqlite3
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from app.laya.native_provider import NativeLayaProvider
from app.laya.ollama_provider import OllamaLayaProvider
from app.laya.routing import get_provider, predict_with_routing
from training.build_datasets import build_task_datasets
from training.compare_models import compare_reports
from training.evaluate_laya import compute_metrics
from training.export_snapshot import export_snapshot
from training.promote_model import promote_model, rollback_model
from training.register_model import register_model
from training.test_ollama_compatibility import assess_ollama_compatibility
from training.validate_dataset import validate_snapshot


def test_provider_routing_and_shadow_mode():
    assert isinstance(get_provider("ollama"), OllamaLayaProvider)
    assert isinstance(get_provider("native"), NativeLayaProvider)
    with pytest.raises(ValueError):
        get_provider("unknown")

    primary = MagicMock()
    primary.predict.return_value = {"answers": {"priority": "HIGH"}}
    shadow = MagicMock()
    shadow.predict.side_effect = RuntimeError("native runtime down")

    with patch("app.laya.routing.get_provider", side_effect=[primary, shadow]):
        res = predict_with_routing({"subject": "Test"}, [], provider_name="ollama", shadow_mode=True)
    assert res == {"answers": {"priority": "HIGH"}}
    primary.predict.assert_called_once()
    shadow.predict.assert_called_once()


def test_snapshot_export_immutability_and_validation(tmp_path: Path):
    db_path = tmp_path / "test.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute(
        "CREATE TABLE emails (message_id TEXT PRIMARY KEY, thread_id TEXT, subject TEXT, body_text TEXT)"
    )
    conn.execute(
        "CREATE TABLE feedback (id INTEGER PRIMARY KEY, message_id TEXT, task TEXT, "
        "predicted_label TEXT, corrected_label TEXT, approved INTEGER, created_at TEXT)"
    )
    conn.execute("INSERT INTO emails VALUES ('m1', 't1', 'Outage', 'Prod down')")
    conn.execute("INSERT INTO emails VALUES ('m2', 't1', 'Re: Outage', 'Still down')")
    conn.execute("INSERT INTO emails VALUES ('m3', 't2', 'Newsletter', 'Weekly news')")
    conn.execute("INSERT INTO feedback VALUES (1, 'm1', 'priority', 'HIGH', 'CRITICAL', 1, '2026-12-06T00:00:00Z')")
    conn.execute("INSERT INTO feedback VALUES (2, 'm2', 'priority', 'HIGH', 'CRITICAL', 1, '2026-12-06T00:01:00Z')")
    conn.execute("INSERT INTO feedback VALUES (3, 'm3', 'priority', 'LOW', 'LOW', 0, '2026-12-06T00:02:00Z')")
    conn.commit()
    conn.close()

    snap_dir = export_snapshot(db_path, tmp_path / "snapshots", snapshot_id="snap_001", confirmed_only=True)
    manifest = json.loads((snap_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["record_count"] == 2
    assert manifest["confirmed_record_count"] == 2

    with pytest.raises(FileExistsError):
        export_snapshot(db_path, tmp_path / "snapshots", snapshot_id="snap_001")

    val_report = validate_snapshot(snap_dir)
    assert val_report["valid"] is True
    assert val_report["total_records"] == 2

    counts = build_task_datasets(snap_dir, tmp_path / "datasets", task="priority")
    assert sum(counts.values()) == 2
    # Both m1 and m2 share thread t1, so all 2 records must land in the same split
    assert 2 in counts.values()


def test_validate_snapshot_rejects_unknown_label(tmp_path: Path):
    snap = tmp_path / "snap_bad"
    snap.mkdir()
    (snap / "records.jsonl").write_text(
        json.dumps({"message_id": "m1", "task": "priority", "corrected_label": "BOGUS"}) + "\n",
        encoding="utf-8",
    )
    report = validate_snapshot(snap)
    assert report["valid"] is False
    assert report["error_count"] == 1


def test_evaluation_comparison_registry_and_compatibility(tmp_path: Path):
    base_preds = [
        {"y_true": "CRITICAL", "y_pred": "HIGH", "confidence": 0.6},
        {"y_true": "LOW", "y_pred": "LOW", "confidence": 0.9},
    ]
    cand_preds = [
        {"y_true": "CRITICAL", "y_pred": "CRITICAL", "confidence": 0.9},
        {"y_true": "LOW", "y_pred": "LOW", "confidence": 0.95},
    ]
    base_metrics = compute_metrics(base_preds)
    cand_metrics = compute_metrics(cand_preds)
    comp = compare_reports(base_metrics, cand_metrics)
    assert comp["promotion_recommended"] is True

    reg_path = tmp_path / "registry.json"
    register_model(reg_path, "v1", "./models/v1", "snap_001", metrics=base_metrics)
    promote_model(reg_path, "v1")
    register_model(reg_path, "v2", "./models/v2", "snap_002", metrics=cand_metrics)
    reg = promote_model(reg_path, "v2")
    assert reg["active_model_id"] == "v2"
    assert reg["previous_model_id"] == "v1"

    rolled = rollback_model(reg_path)
    assert rolled["active_model_id"] == "v1"

    model_dir = tmp_path / "laya-base"
    model_dir.mkdir()
    (model_dir / "config.json").write_text(json.dumps({"model_type": "modernbert"}), encoding="utf-8")
    compat = assess_ollama_compatibility(model_dir)
    assert compat["compatible"] is False
    assert compat["recommended_runtime"] == "native"
