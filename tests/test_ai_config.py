"""Tests for ai_config module."""
import pytest
from ai_config import migrate_config, validate_config, validate_or_raise, ConfigError


class TestMigrateConfig:
    def test_no_migration_needed(self):
        data = {"provider": "local", "_version": 2}
        result = migrate_config(data)
        assert result["_version"] == 2
        assert result["provider"] == "local"

    def test_migrate_max_tokens(self):
        data = {"maxTokens": 500}
        result = migrate_config(data)
        assert result["max_tokens"] == 500
        assert "maxTokens" not in result

    def test_migrate_top_p(self):
        data = {"topP": 0.9}
        result = migrate_config(data)
        assert result["top_p"] == 0.9
        assert "topP" not in result

    def test_migrate_agent_max_iter(self):
        data = {"agentMaxIter": 15}
        result = migrate_config(data)
        assert result["agent_max_iter"] == 15
        assert "agentMaxIter" not in result

    def test_migrate_max_new_tokens(self):
        data = {"maxNewTokens": 200}
        result = migrate_config(data)
        assert result["max_tokens"] == 200
        assert "maxNewTokens" not in result

    def test_current_key_wins(self):
        data = {"maxTokens": 500, "max_tokens": 1000}
        result = migrate_config(data)
        assert result["max_tokens"] == 1000
        assert "maxTokens" not in result

    def test_version_key_set(self):
        data = {"provider": "local"}
        result = migrate_config(data)
        assert result["_version"] == 2


class TestValidateConfig:
    def test_valid_config(self):
        config = {
            "provider": "local",
            "temperature": 0.7,
            "max_tokens": 300,
        }
        ok, errors = validate_config(config)
        assert ok is True
        assert errors == []

    def test_invalid_temperature(self):
        config = {"temperature": 5.0}
        ok, errors = validate_config(config)
        assert ok is False
        assert any("temperature" in e for e in errors)

    def test_bool_is_not_number(self):
        config = {"temperature": True}
        ok, errors = validate_config(config)
        assert ok is False
        assert any("temperature" in e for e in errors)

    def test_validate_or_raise(self):
        config = {"provider": "local", "temperature": 0.7}
        result = validate_or_raise(config)
        assert result == config

    def test_validate_or_raise_invalid(self):
        config = {"temperature": 5.0}
        with pytest.raises(ConfigError):
            validate_or_raise(config)

    def test_unknown_keys(self):
        config = {"unknown_key": "value"}
        ok, errors = validate_config(config)
        assert ok is False
        assert any("unknown" in e for e in errors)
