"""A managed model source for Claude Code agents (trinity-enterprise#1597).

An agent's model use is paid either by its own credential, a Claude
subscription, the platform API key, or — when a provider is registered — a
managed model source. This module is the seam for that fourth choice. With no
provider registered it is inert, and every caller behaves exactly as before.

Protocol (all sync and DB-only: nothing here may touch the network, because
``agent_env`` runs on the agent start path):

    provider.agent_env(agent_name, runtime) -> Optional[dict[str, str]]
        The container env that points this agent's Claude Code at the source,
        or None when the agent is not on it. ``ANTHROPIC_API_KEY`` and
        ``CLAUDE_CODE_OAUTH_TOKEN`` are owned by the seam, not the provider.

    provider.is_managed(agent_name) -> bool

    provider.resolve_model(agent_name, requested, *, stored) -> Optional[str]
        The model a turn of a managed agent runs on, or None when the agent is
        not on the source. ``stored`` is True for a value read from a saved pin
        (a schedule, loop, reminder or the agent's default) and False for a
        value named on an interactive request. Raises
        ``model_catalog.InvalidModelError`` with a sentence for a person when
        the source refuses the value.

    provider.on_other_choice(agent_name) -> None
        The agent was given another way to pay (a subscription, the platform
        key setting). The provider takes it off the source.

Order of precedence for a Claude Code agent: a subscription, then the managed
source, then the platform key, then nothing. Non-Claude runtimes and the system
agent never consult the provider.
"""
from __future__ import annotations

import logging
from typing import Dict, Optional, Protocol

logger = logging.getLogger(__name__)

# Generic marker the agent server reads from its container baseline.
MARKER_ENV = "TRINITY_MODEL_SOURCE"
MARKER_VALUE = "managed"
# The names the seam wrote for the source, so a container that leaves it can be
# cleaned without asking a provider (which may no longer be registered).
NAMES_ENV = "TRINITY_MODEL_SOURCE_ENV"

# Owned by the seam: on the source there is no Anthropic key and no OAuth token.
_SEAM_OWNED = frozenset({"ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN", MARKER_ENV, NAMES_ENV})

# Kept equal to `agent_service.helpers.CLAUDE_RUNTIME_NAMES` by a parity test;
# not imported, so this module stays a leaf.
_CLAUDE_RUNTIMES = frozenset({"claude-code", "claude"})
_SYSTEM_AGENT = "trinity-system"


class ModelSourceUnavailable(RuntimeError):
    """The provider could not say how this agent is paid. The caller stops
    rather than letting the agent start under a different payer."""


class ModelSourceProvider(Protocol):
    def agent_env(self, agent_name: str, runtime: str) -> Optional[Dict[str, str]]: ...

    def is_managed(self, agent_name: str) -> bool: ...

    def resolve_model(
        self, agent_name: str, requested: Optional[str], *, stored: bool
    ) -> Optional[str]: ...

    def on_other_choice(self, agent_name: str) -> None: ...


_provider: Optional[ModelSourceProvider] = None


def register_provider(provider: ModelSourceProvider) -> None:
    """Register the provider. Idempotent (last wins)."""
    global _provider
    _provider = provider
    logger.info("[model_source_provider] provider registered: %s", type(provider).__name__)


def clear_provider() -> None:
    """Drop the provider. Used by tests to restore the inert path."""
    global _provider
    _provider = None


def is_registered() -> bool:
    return _provider is not None


def _eligible(agent_name: str, runtime: Optional[str]) -> bool:
    return (
        _provider is not None
        and (runtime or "claude-code").lower() in _CLAUDE_RUNTIMES
        and agent_name != _SYSTEM_AGENT
    )


def agent_env(agent_name: str, runtime: Optional[str]) -> Optional[Dict[str, str]]:
    """The full env a managed agent's container carries, or None.

    The provider's names plus the seam's own: an empty ``ANTHROPIC_API_KEY``,
    the marker, and the list of names written. Raises
    :class:`ModelSourceUnavailable` when the provider fails.
    """
    if not _eligible(agent_name, runtime):
        return None
    try:
        env = _provider.agent_env(agent_name, runtime or "claude-code")
    except Exception as e:  # noqa: BLE001
        # Type only: the message can carry key material.
        logger.error("[model_source_provider] agent_env failed for %s: %s",
                     agent_name, type(e).__name__)
        raise ModelSourceUnavailable(
            f"The model source could not be read for agent {agent_name}") from None
    if env is None:
        return None
    own = {str(k): str(v) for k, v in env.items() if k not in _SEAM_OWNED}
    own["ANTHROPIC_API_KEY"] = ""
    own[MARKER_ENV] = MARKER_VALUE
    own[NAMES_ENV] = ",".join(sorted(k for k in own if k not in _SEAM_OWNED))
    return own


def is_managed(agent_name: str, runtime: Optional[str] = None) -> bool:
    """Is this agent paid through the managed source? False with no provider."""
    if not _eligible(agent_name, runtime):
        return False
    return bool(_provider.is_managed(agent_name))


def has_leftover(env: Dict[str, str]) -> bool:
    """Does a container env still carry what the seam wrote for the source?"""
    return MARKER_ENV in env or NAMES_ENV in env


def clear_env(env_vars: Dict[str, str]) -> None:
    """Remove what the seam wrote for the source. A no-op when it wrote nothing."""
    names = env_vars.pop(NAMES_ENV, None)
    env_vars.pop(MARKER_ENV, None)
    for name in (names or "").split(","):
        if name and name not in _SEAM_OWNED:
            env_vars.pop(name, None)


def apply_env(env_vars: Dict[str, str], managed: Dict[str, str]) -> None:
    """Point a container env at the source: drop what an earlier application
    left, drop the OAuth token, then write ``managed`` (from :func:`agent_env`)."""
    clear_env(env_vars)
    env_vars.pop("CLAUDE_CODE_OAUTH_TOKEN", None)
    env_vars.update(managed)


def env_matches(env: Dict[str, str], managed: Dict[str, str]) -> bool:
    """Does a running container's env already carry exactly ``managed``?"""
    if env.get("CLAUDE_CODE_OAUTH_TOKEN"):
        return False
    # ``managed`` carries NAMES_ENV, so a name an earlier application wrote and
    # this one no longer writes is drift too.
    return all(env.get(k) == v for k, v in managed.items())
