"""trinity-enterprise#1597 — the managed model source seam: container auth env.

Three sites assemble a Claude Code agent's auth env — creation
(`crud._build_env_vars`), the config-drift recreate
(`lifecycle.recreate_container_with_updated_config`) and the rebuild from
nothing (`lifecycle._apply_persisted_auth_env`) — and one predicate decides
whether a running container's auth env is current
(`helpers.check_api_key_env_matches`). Each is driven here at its own layer.

T-S1  With no provider registered, every site produces exactly today's env
      (golden dicts, written out literally) and the matcher answers as today.
T-S2  A provider's env is applied at create, recreate and rebuild.
T-S3  A subscription wins over the managed source.
T-S4  Non-Claude runtimes and the system agent never consult the provider.
T-S5  On the source: no OAuth token, an empty ANTHROPIC_API_KEY.
T-S6  The matcher converges: provider env present → True; tier, key or URL
      changed → False once; leaving the source → False until the leftover
      names are gone, and the recreate removes them.

Related flow: docs/memory/feature-flows/agent-lifecycle.md
"""
from __future__ import annotations

import asyncio
import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, Mock

os.environ.setdefault("REDIS_URL", "redis://test:test@redis:6379")
os.environ.setdefault("REDIS_PASSWORD", "test")
os.environ.setdefault("REDIS_BACKEND_PASSWORD", "test")
os.environ.setdefault("AGENT_AUTH_SECRET", "0" * 64)
os.environ.setdefault("SECRET_KEY", "x" * 32)
os.environ.setdefault("INTERNAL_API_SECRET", "y" * 32)
os.environ.setdefault("TRINITY_DB_PATH", str(Path(tempfile.gettempdir()) / "trinity-ent1597.db"))
os.environ.setdefault("LOG_ARCHIVE_PATH", str(Path(tempfile.gettempdir()) / "trinity-ent1597-logs"))

import pytest

pytestmark = pytest.mark.unit

# Bound at collection, before sibling harnesses can swap these in sys.modules (#762).
import services.agent_service as _real_agent_service  # noqa: E402
import services.agent_service.crud as _real_crud  # noqa: E402
import services.agent_service.helpers as _real_helpers  # noqa: E402
import services.agent_service.lifecycle as _real_lifecycle  # noqa: E402
import services.model_source_provider as msp  # noqa: E402

_REAL_MODULES = {
    "services.agent_service": _real_agent_service,
    "services.agent_service.crud": _real_crud,
    "services.agent_service.helpers": _real_helpers,
    "services.agent_service.lifecycle": _real_lifecycle,
    "services.model_source_provider": msp,
}

PLATFORM_KEY = "sk-platform-placeholder"
SUB_TOKEN = "oauth-subscription-placeholder"
SOURCE_KEY = "source-key-placeholder"


@pytest.fixture(autouse=True)
def _pinned(monkeypatch):
    for name, module in _REAL_MODULES.items():
        monkeypatch.setitem(sys.modules, name, module)
    msp.clear_provider()
    yield
    msp.clear_provider()


class _Provider:
    """A stand-in provider: agents in ``managed`` are on the source."""

    def __init__(self, managed=("scout",), *, tier="tier-b", url="https://source.example/route",
                 key=SOURCE_KEY):
        self.managed = set(managed)
        self.tier, self.url, self.key = tier, url, key
        self.calls = []

    def agent_env(self, agent_name, runtime):
        self.calls.append(("agent_env", agent_name, runtime))
        if agent_name not in self.managed:
            return None
        return {
            "ANTHROPIC_BASE_URL": self.url,
            "ANTHROPIC_AUTH_TOKEN": self.key,
            "ANTHROPIC_MODEL": self.tier,
            # Seam-owned names a provider must not be able to set:
            "ANTHROPIC_API_KEY": "should-be-ignored",
            "CLAUDE_CODE_OAUTH_TOKEN": "should-be-ignored",
        }

    def is_managed(self, agent_name):
        self.calls.append(("is_managed", agent_name))
        return agent_name in self.managed

    def resolve_model(self, agent_name, requested, *, stored):
        return None

    def on_other_choice(self, agent_name):
        self.calls.append(("on_other_choice", agent_name))


def _managed_env(p: _Provider) -> dict:
    return {
        "ANTHROPIC_BASE_URL": p.url,
        "ANTHROPIC_AUTH_TOKEN": p.key,
        "ANTHROPIC_MODEL": p.tier,
        "ANTHROPIC_API_KEY": "",
        "TRINITY_MODEL_SOURCE": "managed",
        "TRINITY_MODEL_SOURCE_ENV": "ANTHROPIC_AUTH_TOKEN,ANTHROPIC_BASE_URL,ANTHROPIC_MODEL",
    }


def _fake_db(*, subscription=None, platform=True):
    db = MagicMock()
    db.get_agent_subscription_id.return_value = subscription
    db.get_subscription_token.return_value = SUB_TOKEN if subscription else None
    db.get_use_platform_api_key.return_value = platform
    db.get_agent_github_pat.return_value = None
    db.get_git_config.return_value = None
    db.get_guardrails_config.return_value = None
    db.get_resource_limits.return_value = None
    db.get_public_mount_path.return_value = "/home/developer/public"
    db.get_shared_folder_config.return_value = None
    db.get_file_sharing_enabled.return_value = False
    return db


# ---------------------------------------------------------------------------
# Drivers — each runs the real production function.
# ---------------------------------------------------------------------------

def _rebuild_env(monkeypatch, agent, runtime, *, start=None, **db_kw) -> dict:
    mod = _real_lifecycle
    monkeypatch.setattr(mod, "db", _fake_db(**db_kw))
    monkeypatch.setattr(mod, "get_anthropic_api_key", lambda: PLATFORM_KEY)
    monkeypatch.setattr(mod, "_apply_git_env_from_db", lambda *a, **k: None)
    monkeypatch.setattr(mod, "derive_agent_token", lambda name: f"tok-{name}")
    monkeypatch.delenv("AGENT_TOOL_STALL_LIMIT_S", raising=False)
    monkeypatch.delenv("AGENT_IDLE_FINALIZE_S", raising=False)
    env = dict(start or {})
    mod._apply_persisted_auth_env(agent, env, runtime)
    return env


class _Old:
    def __init__(self, env):
        self.status = "running"
        self.short_id = "cafe1234"
        self.attrs = {
            "Image": "sha256:old",
            "Config": {
                "Env": [f"{k}={v}" for k, v in env.items()],
                "Labels": {"trinity.ssh-port": "2222"},
                "Image": "trinity-agent-base:latest",
            },
            "Mounts": [],
            "HostConfig": {"RestartPolicy": {"Name": "unless-stopped"}},
        }


def _recreate_env(monkeypatch, agent, old_env, **db_kw) -> dict:
    mod = _real_lifecycle
    captured = {}

    async def _fake_provision(agent_name, **kwargs):
        captured.update(kwargs)
        return _Old({})

    monkeypatch.setattr(mod, "_provision_folders_and_run_agent_container", _fake_provision)
    monkeypatch.setattr(mod, "container_stop", AsyncMock())
    monkeypatch.setattr(mod, "container_remove", AsyncMock())
    monkeypatch.setattr(mod, "validate_base_image", MagicMock())
    monkeypatch.setattr(mod, "image_get", AsyncMock(return_value=MagicMock(labels={})))
    monkeypatch.setattr(mod, "get_anthropic_api_key", lambda: PLATFORM_KEY)
    monkeypatch.setattr(mod, "get_agent_full_capabilities", lambda: False)
    monkeypatch.setattr(mod, "get_agent_default_resources", lambda: {"cpu": "2", "memory": "4g"})
    monkeypatch.setattr(mod, "derive_agent_token", lambda name: f"tok-{name}")
    monkeypatch.setattr(mod, "_apply_git_env_from_db", lambda *a, **k: None)
    monkeypatch.setattr(mod, "_git_token_coverage", AsyncMock(return_value=False))
    monkeypatch.setattr(mod, "db", _fake_db(**db_kw))
    asyncio.run(mod.recreate_container_with_updated_config(agent, _Old(old_env), "owner"))
    assert "env_vars" in captured, "the recreate never reached the provision tail"
    return captured["env_vars"]


_AUTH_NAMES = {
    "ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_BASE_URL",
    "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_MODEL", "TRINITY_MODEL_SOURCE",
    "TRINITY_MODEL_SOURCE_ENV",
}


def _auth(env: dict) -> dict:
    return {k: v for k, v in env.items() if k in _AUTH_NAMES}


def _create_env(monkeypatch, agent, runtime, *, auto_sub=None) -> tuple[dict, object]:
    mod = _real_crud
    monkeypatch.setattr(mod, "db", _fake_db())
    monkeypatch.setattr(mod, "get_anthropic_api_key", lambda: PLATFORM_KEY)
    monkeypatch.setattr(mod, "_apply_gemini_and_otel_env", lambda c, e: None)
    monkeypatch.setattr(mod, "_apply_mcp_and_auth_env", lambda c, e, k, u: None)
    monkeypatch.setattr(mod, "_apply_github_env", lambda *a, **k: None)
    import services.subscription_service as subs
    sub = SimpleNamespace(id="sub-auto", name="auto") if auto_sub else None
    monkeypatch.setattr(subs, "select_subscription_for_new_agent", lambda: sub)
    mod.db.get_subscription_token.return_value = SUB_TOKEN if auto_sub else None
    monkeypatch.delenv("PULL_MODE_PILOT_AGENTS", raising=False)
    config = SimpleNamespace(
        name=agent, runtime=runtime, runtime_model=None, template=None, run_limits=None,
    )
    tr = SimpleNamespace(github_repo_for_agent=None, github_pat_for_agent=None, fork_upstream_repo=None,
                         git_working_branch=None, git_token_broker=False)
    env, assigned = mod._build_env_vars(config, None, "http://mcp", tr)
    return env, assigned


# ---------------------------------------------------------------------------
# T-S1 — no provider: golden, literally today's env
# ---------------------------------------------------------------------------

_STALE = {"ANTHROPIC_API_KEY": "sk-stale", "CLAUDE_CODE_OAUTH_TOKEN": "oauth-stale", "KEEP": "1"}


@pytest.mark.parametrize("runtime,db_kw,expected", [
    ("claude-code", {"subscription": "sub-1"},
     {"CLAUDE_CODE_OAUTH_TOKEN": SUB_TOKEN, "KEEP": "1"}),
    ("claude-code", {"platform": True},
     {"ANTHROPIC_API_KEY": PLATFORM_KEY, "KEEP": "1"}),
    ("claude-code", {"platform": False}, {"KEEP": "1"}),
    ("gemini-cli", {"subscription": "sub-1"}, {"KEEP": "1"}),
], ids=["sub", "platform", "none", "non-claude"])
def test_rebuild_without_provider_is_todays_env(monkeypatch, runtime, db_kw, expected):
    env = _rebuild_env(monkeypatch, "scout", runtime, start=_STALE, **db_kw)
    assert {k: v for k, v in env.items() if k in _AUTH_NAMES | {"KEEP"}} == expected


@pytest.mark.parametrize("old_runtime,db_kw,expected", [
    ("claude-code", {"subscription": "sub-1"}, {"CLAUDE_CODE_OAUTH_TOKEN": SUB_TOKEN}),
    ("claude-code", {"platform": True}, {"ANTHROPIC_API_KEY": PLATFORM_KEY}),
    ("claude-code", {"platform": False}, {}),
    # Recreate keeps a non-Claude agent's own ANTHROPIC_API_KEY (rebuild drops it).
    ("codex", {"subscription": "sub-1"}, {"ANTHROPIC_API_KEY": "sk-stale"}),
], ids=["sub", "platform", "none", "non-claude"])
def test_recreate_without_provider_is_todays_env(monkeypatch, old_runtime, db_kw, expected):
    old = dict(_STALE, AGENT_RUNTIME=old_runtime)
    env = _recreate_env(monkeypatch, "scout", old, **db_kw)
    assert _auth(env) == expected
    assert env["KEEP"] == "1"


@pytest.mark.parametrize("runtime,auto_sub,expected,assigned", [
    ("claude-code", True, {"CLAUDE_CODE_OAUTH_TOKEN": SUB_TOKEN}, "sub-auto"),
    ("claude-code", False, {"ANTHROPIC_API_KEY": PLATFORM_KEY}, None),
    ("gemini-cli", True, {"ANTHROPIC_API_KEY": PLATFORM_KEY}, None),
], ids=["auto-sub", "platform", "non-claude"])
def test_create_without_provider_is_todays_env(monkeypatch, runtime, auto_sub, expected, assigned):
    env, got = _create_env(monkeypatch, "scout", runtime, auto_sub=auto_sub)
    assert _auth(env) == expected
    assert got == assigned


# ---------------------------------------------------------------------------
# T-S2 / T-S3 / T-S4 / T-S5 — with a provider
# ---------------------------------------------------------------------------

def test_rebuild_applies_the_source(monkeypatch):
    p = _Provider()
    msp.register_provider(p)
    env = _rebuild_env(monkeypatch, "scout", "claude-code", start=_STALE, platform=True)
    assert _auth(env) == _managed_env(p)


def test_recreate_applies_the_source(monkeypatch):
    p = _Provider()
    msp.register_provider(p)
    env = _recreate_env(monkeypatch, "scout", dict(_STALE, AGENT_RUNTIME="claude-code"),
                        platform=True)
    assert _auth(env) == _managed_env(p)


def test_create_applies_the_source_and_skips_auto_assign(monkeypatch):
    p = _Provider()
    msp.register_provider(p)
    env, assigned = _create_env(monkeypatch, "scout", "claude-code", auto_sub=True)
    assert _auth(env) == _managed_env(p)
    assert assigned is None


def test_subscription_wins_over_the_source(monkeypatch):
    p = _Provider()
    msp.register_provider(p)
    env = _rebuild_env(monkeypatch, "scout", "claude-code", start=_STALE, subscription="sub-1")
    assert _auth(env) == {"CLAUDE_CODE_OAUTH_TOKEN": SUB_TOKEN}
    env = _recreate_env(monkeypatch, "scout", dict(_STALE, AGENT_RUNTIME="claude-code"),
                        subscription="sub-1")
    assert _auth(env) == {"CLAUDE_CODE_OAUTH_TOKEN": SUB_TOKEN}


@pytest.mark.parametrize("agent,runtime", [
    ("scout", "gemini-cli"), ("scout", "codex"), ("scout", "opencode"),
    ("trinity-system", "claude-code"),
])
def test_non_claude_and_system_never_consult_the_provider(monkeypatch, agent, runtime):
    p = _Provider(managed=(agent,))
    msp.register_provider(p)
    _rebuild_env(monkeypatch, agent, runtime, start=_STALE, platform=True)
    _recreate_env(monkeypatch, agent, dict(_STALE, AGENT_RUNTIME=runtime), platform=True)
    _create_env(monkeypatch, agent, runtime)
    assert p.calls == []
    assert msp.is_managed(agent, runtime) is False


def test_provider_failure_stops_the_start_rather_than_change_payer(monkeypatch):
    class _Broken(_Provider):
        def agent_env(self, agent_name, runtime):
            raise RuntimeError("db down " + SOURCE_KEY)

    msp.register_provider(_Broken())
    with pytest.raises(msp.ModelSourceUnavailable) as e:
        _rebuild_env(monkeypatch, "scout", "claude-code", platform=True)
    assert SOURCE_KEY not in str(e.value)


# ---------------------------------------------------------------------------
# Leaving the source: the recreate removes what the seam wrote
# ---------------------------------------------------------------------------

def test_leaving_the_source_removes_its_names_on_recreate(monkeypatch):
    p = _Provider()
    old = dict(_managed_env(p), AGENT_RUNTIME="claude-code", KEEP="1")
    # Agent left: provider says not managed; platform key setting is on.
    msp.register_provider(_Provider(managed=()))
    env = _recreate_env(monkeypatch, "scout", old, platform=True)
    assert _auth(env) == {"ANTHROPIC_API_KEY": PLATFORM_KEY}
    assert env["KEEP"] == "1"


def test_leftover_names_are_removed_even_with_no_provider(monkeypatch):
    """The entitlement went away: no provider, and the container still points
    at the source. The recreate removes the names without asking anyone."""
    p = _Provider()
    old = dict(_managed_env(p), AGENT_RUNTIME="claude-code")
    env = _recreate_env(monkeypatch, "scout", old, platform=False)
    assert _auth(env) == {}


# ---------------------------------------------------------------------------
# T-S6 — the drift matcher
# ---------------------------------------------------------------------------

def _container(env: dict):
    return SimpleNamespace(attrs={"Config": {"Env": [f"{k}={v}" for k, v in env.items()]}})


def _matches(monkeypatch, env, **db_kw) -> bool:
    mod = _real_helpers
    monkeypatch.setattr(mod, "db", _fake_db(**db_kw))
    monkeypatch.setattr(mod, "get_anthropic_api_key", lambda: PLATFORM_KEY)
    return mod.check_api_key_env_matches(_container(env), "scout")


@pytest.mark.parametrize("env,db_kw,expected", [
    ({"CLAUDE_CODE_OAUTH_TOKEN": SUB_TOKEN}, {"subscription": "sub-1"}, True),
    ({"CLAUDE_CODE_OAUTH_TOKEN": "other"}, {"subscription": "sub-1"}, False),
    ({"ANTHROPIC_API_KEY": PLATFORM_KEY}, {"platform": True}, True),
    ({"ANTHROPIC_API_KEY": "old"}, {"platform": True}, False),
    ({}, {"platform": False}, True),
    ({"ANTHROPIC_API_KEY": ""}, {"platform": False}, True),
    ({"ANTHROPIC_API_KEY": "", "AGENT_RUNTIME": "codex"}, {"platform": True}, False),
], ids=["sub", "sub-stale", "platform", "platform-stale", "none", "none-empty", "codex"])
def test_matcher_without_provider_is_todays(monkeypatch, env, db_kw, expected):
    assert _matches(monkeypatch, env, **db_kw) is expected


def test_matcher_accepts_a_current_managed_container(monkeypatch):
    p = _Provider()
    msp.register_provider(p)
    env = dict(_managed_env(p), AGENT_RUNTIME="claude-code")
    # use_platform_api_key is still 1 in the DB: without the managed branch the
    # matcher would see an empty key and recreate on every start.
    assert _matches(monkeypatch, env, platform=True) is True


@pytest.mark.parametrize("change", ["tier", "key", "url"])
def test_matcher_sees_a_changed_source_env_once(monkeypatch, change):
    p = _Provider()
    env = dict(_managed_env(p), AGENT_RUNTIME="claude-code")
    msp.register_provider(_Provider(**{change: "changed"}))
    assert _matches(monkeypatch, env, platform=True) is False
    # The recreate converges in one pass.
    new = _recreate_env(monkeypatch, "scout", env, platform=True)
    assert _matches(monkeypatch, new, platform=True) is True


def test_matcher_sees_a_platform_container_entering_the_source(monkeypatch):
    msp.register_provider(_Provider())
    assert _matches(monkeypatch, {"ANTHROPIC_API_KEY": PLATFORM_KEY}, platform=True) is False


def test_matcher_sees_an_oauth_token_on_a_managed_container(monkeypatch):
    p = _Provider()
    msp.register_provider(p)
    env = dict(_managed_env(p), CLAUDE_CODE_OAUTH_TOKEN="x")
    assert _matches(monkeypatch, env, platform=True) is False


@pytest.mark.parametrize("db_kw", [{"platform": True}, {"platform": False},
                                   {"subscription": "sub-1"}])
def test_matcher_sees_leftover_source_names_after_leaving(monkeypatch, db_kw):
    p = _Provider()
    env = dict(_managed_env(p), AGENT_RUNTIME="claude-code")
    if "subscription" in db_kw:
        env["CLAUDE_CODE_OAUTH_TOKEN"] = SUB_TOKEN
        env.pop("ANTHROPIC_API_KEY")
    if db_kw.get("platform"):
        env["ANTHROPIC_API_KEY"] = PLATFORM_KEY
    # No provider: the entitlement went away.
    assert _matches(monkeypatch, env, **db_kw) is False
    new = _recreate_env(monkeypatch, "scout", env, **db_kw)
    assert _matches(monkeypatch, new, **db_kw) is True


def test_seam_runtime_names_match_helpers():
    assert msp._CLAUDE_RUNTIMES == _real_helpers.CLAUDE_RUNTIME_NAMES
    from db.agents import SYSTEM_AGENT_NAME
    assert msp._SYSTEM_AGENT == SYSTEM_AGENT_NAME
