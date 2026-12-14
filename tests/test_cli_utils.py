"""Tests for cli_utils module."""
from cli_utils import FlagParser, flag_bool, flag_value, flag_values, parse_ports


class TestParsePorts:
    def test_single_port(self) -> None:
        assert parse_ports("80") == [80]

    def test_multiple_ports(self) -> None:
        assert parse_ports("80,443,8080") == [80, 443, 8080]

    def test_empty(self) -> None:
        assert parse_ports("") == []

    def test_ignores_non_ascii(self) -> None:
        assert parse_ports("80,²") == [80]

    def test_ignores_invalid(self) -> None:
        assert parse_ports("abc") == []


class TestFlagParser:
    def setup_method(self) -> None:
        self.fp = FlagParser(["--host", "example.com", "--port", "8080", "--verbose"])

    def test_value(self) -> None:
        assert self.fp.value("--host") == "example.com"
        assert self.fp.value("--missing", "default") == "default"

    def test_values(self) -> None:
        fp = FlagParser(["--host", "a", "--host", "b", "--host", "c"])
        assert fp.values("--host") == ["a", "b", "c"]

    def test_bool(self) -> None:
        assert self.fp.bool("--verbose") is True
        assert self.fp.bool("--missing") is False

    def test_positional(self) -> None:
        fp = FlagParser(["--host", "example.com", "arg1", "arg2"])
        positional = fp.positional()
        assert "arg1" in positional
        assert "arg2" in positional
        assert "example.com" not in positional  # consumed flag value should not appear

    def test_positional_with_flags_after_positional(self) -> None:
        fp = FlagParser(["arg1", "--host", "example.com", "arg2"])
        positional = fp.positional()
        assert "arg1" in positional
        assert "arg2" in positional
        assert "example.com" not in positional


class TestFlagHelpers:
    def test_flag_value(self) -> None:
        args = ["--host", "example.com"]
        assert flag_value(args, "--host") == "example.com"
        assert flag_value(args, "--missing", "default") == "default"

    def test_flag_values(self) -> None:
        args = ["--host", "a", "--host", "b"]
        assert flag_values(args, "--host") == ["a", "b"]

    def test_flag_bool(self) -> None:
        args = ["--verbose"]
        assert flag_bool(args, "--verbose") is True
        assert flag_bool(args, "--missing") is False
