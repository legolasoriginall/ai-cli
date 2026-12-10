"""Property-based tests (hypothesis). Skipped when hypothesis is absent so
minimal installs still run the rest of the suite."""

import string

import pytest

hypothesis = pytest.importorskip("hypothesis")
from hypothesis import given, settings  # noqa: E402
from hypothesis import strategies as st  # noqa: E402

import ai_config  # noqa: E402
import cache_utils  # noqa: E402
import cli_utils  # noqa: E402
import redaction  # noqa: E402
from errors import AiCliError, ErrorCode, classify  # noqa: E402

FAST = settings(max_examples=120, deadline=None)


@given(st.text(max_size=300))
@FAST
def test_redact_is_idempotent(text):
    once = redaction.redact(text)
    assert redaction.redact(once) == once


@given(st.text(alphabet=string.ascii_letters + string.digits, min_size=10, max_size=40))
@FAST
def test_redact_never_leaks_kv_secret(secret):
    out = redaction.redact(f"password={secret} other=1")
    assert secret not in out
    assert redaction.MASK in out


@given(st.lists(st.integers(min_value=0, max_value=65535), max_size=12))
@FAST
def test_parse_ports_roundtrip_values_survive(ports):
    parsed = cli_utils.parse_ports(",".join(str(p) for p in ports))
    assert parsed == ports


@given(st.text(max_size=60))
@FAST
def test_parse_ports_only_returns_nonnegative_ints(raw):
    parsed = cli_utils.parse_ports(raw)
    assert all(isinstance(p, int) and p >= 0 for p in parsed)
    assert len(parsed) <= raw.count(",") + 1


@given(st.integers(min_value=1, max_value=20),
       st.lists(st.text(alphabet="abcde", min_size=1, max_size=3), max_size=60))
@FAST
def test_lru_cache_never_exceeds_bound(capacity, keys):
    cache = cache_utils.LRUCache(capacity)
    for key in keys:
        cache.set(key, key)
        assert len(cache) <= capacity
    assert cache.stats()["size"] == len(cache)


@given(st.one_of(st.text(max_size=20), st.integers(), st.floats(allow_nan=False),
                 st.booleans(), st.none(), st.lists(st.integers(), max_size=3)))
@FAST
def test_coerce_never_raises_and_matches_default_type(value):
    for default in (True, 7, 0.5, "x"):
        coerced = ai_config._coerce(value, default)
        assert isinstance(coerced, type(default))


@given(st.dictionaries(
    st.text(alphabet=string.ascii_letters + string.digits + "_", min_size=1, max_size=12),
    st.one_of(st.text(max_size=10), st.integers(), st.booleans()),
    max_size=12))
@FAST
def test_migrate_config_stamps_version_and_keeps_current_keys(data):
    migrated = ai_config.migrate_config(data)
    assert migrated[ai_config.VERSION_KEY] == ai_config.CONFIG_VERSION
    for key in ai_config.DEFAULTS:
        if key in data:
            assert migrated[key] == data[key]


@given(st.sampled_from(list(ErrorCode)), st.text(max_size=30))
@FAST
def test_error_payload_roundtrip(code, message):
    err = AiCliError(message, code=code)
    payload = err.to_dict()
    assert payload["code"] == code.value
    # Empty messages fall back to the class name so the wire field is never blank.
    assert payload["error"] == (message or "AiCliError")
    assert classify(err) is err


@given(st.dictionaries(
    st.sampled_from(["prompt", "system", "history", "temperature", "top_p",
                     "max_new_tokens", "command_only", "noise"]),
    st.one_of(st.text(max_size=12), st.integers(0, 300), st.floats(0, 2, allow_nan=False)),
    max_size=8))
@FAST
def test_cache_key_is_order_insensitive(data):
    import ai_server

    shuffled = dict(reversed(list(data.items())))
    assert ai_server.make_cache_key(data) == ai_server.make_cache_key(shuffled)
