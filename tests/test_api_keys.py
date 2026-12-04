import pytest

from core.api_provision import APIKeys


def test_private_credential_file_overrides_legacy_yaml(tmp_path, monkeypatch):
    config = tmp_path / "arc.yaml"
    config.write_text('api_keys:\n  xai: "${ARC_XAI_KEY}"\n')
    key_file = tmp_path / "xai.key"
    key_file.write_text("file-secret\n")
    key_file.chmod(0o600)
    monkeypatch.setenv("ARC_XAI_KEY_FILE", str(key_file))
    monkeypatch.setenv("ARC_XAI_KEY", "env-secret")
    assert APIKeys.from_config(str(config)).xai == "file-secret"


def test_world_readable_credential_file_is_rejected(tmp_path, monkeypatch):
    key_file = tmp_path / "xai.key"
    key_file.write_text("file-secret")
    key_file.chmod(0o644)
    monkeypatch.setenv("ARC_XAI_KEY_FILE", str(key_file))
    with pytest.raises(ValueError, match="private"):
        APIKeys.from_env()
