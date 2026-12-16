from pathlib import Path
import recover as rec
import recover_advanced as ra
import recover_full_test


def test_recover_test_full_end_to_end(tmp_path: Path) -> None:
    old_backup_dir = rec.BACKUP_DIR
    old_audit_file = rec.RECOVERY_AUDIT_FILE
    old_checkpoint_file = ra.CHECKPOINT_FILE

    report = recover_full_test.recover_full_test(str(tmp_path))

    assert report["ok"] is True, report
    assert report["checks_failed"] == 0
    assert report["checks_total"] == 9
    names = {check["name"] for check in report["checks"]}
    assert names == {
        "cancellation + resume",
        "rollback + hash audit",
        "retention + diff + gc",
        "encrypted backup",
        "hard-linked versioning",
        "directory restore",
        "corrupted image restore",
        "optional inpainting honesty",
        "MCP recovery server",
    }
    inpainting = next(c for c in report["checks"] if c["name"] == "optional inpainting honesty")
    assert inpainting["details"]["original_guaranteed"] is False
    assert inpainting["details"]["external_hf_model_live_tested"] is False
    assert any("original_guaranteed" in limit for limit in report["known_limits"])
    assert report["sandbox_cleaned"] is True
    assert not __import__("pathlib").Path(report["sandbox"]).exists()
    assert rec.BACKUP_DIR == old_backup_dir
    assert rec.RECOVERY_AUDIT_FILE == old_audit_file
    assert ra.CHECKPOINT_FILE == old_checkpoint_file
