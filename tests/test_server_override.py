"""Tests for runtime base_url override: --server flag, env vars, create_cli param."""

from __future__ import annotations

import sys
from unittest.mock import MagicMock

import click.testing
import pytest

from cliyard.runtime.runner import (
    _resolve_base_url_override,
    create_cli,
    extract_auth_override,
    extract_server_override,
)

FIXTURES_DIR = "tests/fixtures/spec-dir"


@pytest.fixture(autouse=True)
def _no_saved_profile(monkeypatch, tmp_path):
    """Isolate tests from any ~/.cliyard/credentials.yaml on this host."""
    monkeypatch.delenv("CLIYARD_SERVER", raising=False)
    monkeypatch.delenv("TEST_SERVICE_SERVER", raising=False)
    monkeypatch.setattr("cliyard.client.credentials.CLIYARD_DIR", str(tmp_path))
    monkeypatch.setattr(
        "cliyard.client.credentials.CREDENTIALS_PATH",
        str(tmp_path / "credentials.yaml"),
    )
    from cliyard.client import credentials

    credentials.clear_runtime_profiles()
    yield
    credentials.clear_runtime_profiles()


@pytest.fixture
def http_mock(monkeypatch):
    """Record every request URL sent by HttpClient."""
    calls: list[str] = []

    def _mock_request(self_obj, method, url, data=None, query_params=None, headers=None, timeout=None, files=None):
        calls.append(url)
        resp = MagicMock()
        resp.json.return_value = {}
        resp.status_code = 200
        resp.text = ""
        return resp

    monkeypatch.setattr("cliyard.client.http.HttpClient.request", _mock_request)
    return calls


def _invoke_list(cli):
    runner = click.testing.CliRunner()
    return runner.invoke(cli, ["repos", "list"])


# ---------------------------------------------------------------------------
# extract_server_override
# ---------------------------------------------------------------------------


class TestExtractServerOverride:
    def test_server_space_separated(self):
        argv, server = extract_server_override(["--server", "http://staging", "repos", "list"])
        assert server == "http://staging"
        assert argv == ["repos", "list"]

    def test_server_equals_form(self):
        argv, server = extract_server_override(["--server=http://staging", "repos"])
        assert server == "http://staging"
        assert argv == ["repos"]

    def test_short_flag(self):
        argv, server = extract_server_override(["-s", "http://staging", "repos"])
        assert server == "http://staging"
        assert argv == ["repos"]

    def test_short_flag_equals_form(self):
        argv, server = extract_server_override(["-s=http://staging", "repos"])
        assert server == "http://staging"
        assert argv == ["repos"]

    def test_no_override(self):
        argv, server = extract_server_override(["repos", "list", "--page=2"])
        assert server is None
        assert argv == ["repos", "list", "--page=2"]

    def test_unrelated_options_untouched(self):
        argv, server = extract_server_override(["--format", "yaml", "repos"])
        assert server is None
        assert argv == ["--format", "yaml", "repos"]


# ---------------------------------------------------------------------------
# _resolve_base_url_override
# ---------------------------------------------------------------------------


class TestResolveBaseUrlOverride:
    def test_explicit_param_wins(self, monkeypatch):
        monkeypatch.setenv("CLIYARD_SERVER", "http://env")
        assert _resolve_base_url_override("my-cli", "http://param") == "http://param"

    def test_service_name_env(self, monkeypatch):
        monkeypatch.setenv("MY_CLI_SERVER", "http://service-env")
        assert _resolve_base_url_override("my-cli", None) == "http://service-env"

    def test_cliyard_env_fallback(self, monkeypatch):
        monkeypatch.setenv("CLIYARD_SERVER", "http://generic")
        assert _resolve_base_url_override("my-cli", None) == "http://generic"

    def test_service_env_beats_generic(self, monkeypatch):
        monkeypatch.setenv("MY_CLI_SERVER", "http://service-env")
        monkeypatch.setenv("CLIYARD_SERVER", "http://generic")
        assert _resolve_base_url_override("my-cli", None) == "http://service-env"

    def test_none_when_nothing_set(self):
        assert _resolve_base_url_override("my-cli", None) is None


# ---------------------------------------------------------------------------
# create_cli base_url_override
# ---------------------------------------------------------------------------


class TestCreateCliOverride:
    def test_spec_default_url_used_without_override(self, http_mock):
        cli = create_cli(FIXTURES_DIR)
        result = _invoke_list(cli)
        assert result.exit_code == 0
        assert http_mock == ["https://httpbin.org/repos"]

    def test_env_cliyard_server_override(self, http_mock, monkeypatch):
        monkeypatch.setenv("CLIYARD_SERVER", "http://override.example.com")
        cli = create_cli(FIXTURES_DIR)
        result = _invoke_list(cli)
        assert result.exit_code == 0
        assert http_mock == ["http://override.example.com/repos"]

    def test_service_name_env_override(self, http_mock, monkeypatch):
        monkeypatch.setenv("TEST_SERVICE_SERVER", "http://svc.example.com")
        cli = create_cli(FIXTURES_DIR)
        result = _invoke_list(cli)
        assert result.exit_code == 0
        assert http_mock == ["http://svc.example.com/repos"]

    def test_explicit_param_beats_env(self, http_mock, monkeypatch):
        monkeypatch.setenv("CLIYARD_SERVER", "http://env.example.com")
        cli = create_cli(FIXTURES_DIR, base_url_override="http://param.example.com")
        result = _invoke_list(cli)
        assert result.exit_code == 0
        assert http_mock == ["http://param.example.com/repos"]


# ---------------------------------------------------------------------------
# extract_auth_override
# ---------------------------------------------------------------------------


class TestExtractAuthOverride:
    def test_auth_space_separated(self):
        argv, auth = extract_auth_override(["--auth", "demo", "repos", "list"])
        assert auth == "demo"
        assert argv == ["repos", "list"]

    def test_auth_equals_form(self):
        argv, auth = extract_auth_override(["repos", "--auth=demo"])
        assert auth == "demo"
        assert argv == ["repos"]

    def test_short_flag_not_hijacked(self):
        # -a is a common sub-command alias; the runner must not consume it.
        argv, auth = extract_auth_override(["-a", "demo", "repos"])
        assert auth is None
        assert argv == ["-a", "demo", "repos"]

    def test_no_override(self):
        argv, auth = extract_auth_override(["repos", "list", "--page=2"])
        assert auth is None
        assert argv == ["repos", "list", "--page=2"]


# ---------------------------------------------------------------------------
# --auth profile selection
# ---------------------------------------------------------------------------


class TestAuthProfileSelection:
    def test_profile_endpoint_used(self, http_mock, monkeypatch):
        from cliyard.client import credentials

        monkeypatch.setattr(
            credentials,
            "get_profile",
            lambda name, service=None: (
                {"endpoint": "http://auth.example.com"} if name == "demo" else None
            ),
        )
        cli = create_cli(FIXTURES_DIR, auth_profile="demo")
        result = _invoke_list(cli)
        assert result.exit_code == 0
        assert http_mock == ["http://auth.example.com/repos"]

    def test_unknown_profile_fails(self, monkeypatch):
        from cliyard.client import credentials

        monkeypatch.setattr(credentials, "get_profile", lambda name, service=None: None)
        monkeypatch.setattr(
            credentials, "list_profiles", lambda service=None: {"a": {}, "b": {}}
        )
        with pytest.raises(click.ClickException, match="Unknown auth profile"):
            create_cli(FIXTURES_DIR, auth_profile="nope")

    def test_runtime_profile_not_persisted(self, monkeypatch):
        from cliyard.client import credentials

        monkeypatch.setattr(
            credentials,
            "get_profile",
            lambda name, service=None: {"endpoint": "http://auth.example.com"},
        )
        cli = create_cli(FIXTURES_DIR, auth_profile="demo")
        assert cli is not None
        runtime = credentials.get_runtime_profile("test-service")
        assert runtime["endpoint"] == "http://auth.example.com"
        assert runtime["_name"] == "demo"
        # Nothing written to the (isolated) credentials file.
        assert credentials.list_profiles("test-service") == {}


# ---------------------------------------------------------------------------
# Top-level --auth option (native Click, visible in --help)
# ---------------------------------------------------------------------------


class TestAuthFlagVisible:
    def test_help_shows_auth_option(self):
        cli = create_cli(FIXTURES_DIR)
        result = click.testing.CliRunner().invoke(cli, ["--help"])
        assert result.exit_code == 0
        assert "--auth" in result.output

    def test_help_hides_server_option(self):
        cli = create_cli(FIXTURES_DIR)
        result = click.testing.CliRunner().invoke(cli, ["--help"])
        assert result.exit_code == 0
        assert "--server" not in result.output

    def test_no_flag_uses_spec_url(self, http_mock):
        cli = create_cli(FIXTURES_DIR)
        runner = click.testing.CliRunner()
        result = runner.invoke(cli, ["repos", "list"])
        assert result.exit_code == 0
        assert http_mock == ["https://httpbin.org/repos"]
