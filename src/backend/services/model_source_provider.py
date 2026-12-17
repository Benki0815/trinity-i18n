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

    Optional:

    provider.describe_refusal(agent_name, refusal) -> Optional[str]
        A person's sentence for a refusal ``{source_status, source_code,
        message}``; the source's own sentence when absent or failing.

    provider.secret_prefixes() -> list[str]
        Key prefixes the backend sanitizer redacts (the agent's baseline
        carries the same list).

    async provider.prepare_create(agent_name, runtime, request) -> bool
        Called by the create path before it builds the container env: True
        when the new agent starts on the source (the provider has written what
        ``agent_env`` reads), False when the create goes on as today. May raise
        an exception carrying ``status_code``, ``code`` and ``message`` to
        refuse the create before any container exists.

    provider.abandon_create(agent_name) -> None
        A create the provider prepared failed: undo it (DB only).

Order of precedence for a Claude Code agent: a subscription, then the managed
source, then the platform key, then nothing. Non-Claude runtimes and the system
agent never consult the provider.
"""
from __future__ import annotations

import logging
import re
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


class ModelSourceCreateRefused(Exception):
    """The provider refused a create: ``status_code``, ``code`` and a sentence
    for a person. Never carries key material."""

    def __init__(self, status_code: int, code: str, message: str):
        self.status_code, self.code, self.message = status_code, code, message
        super().__init__(message)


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
    # E11 (backend half): a key shape only the provider knows is redacted here
    # too. The provider puts the same prefixes in the agent's baseline.
    prefixes = getattr(provider, "secret_prefixes", None)
    if prefixes is not None:
        try:
            from utils.credential_sanitizer import register_extra_secret_prefix
            for prefix in prefixes() or ():
                register_extra_secret_prefix(prefix)
        except Exception as e:  # noqa: BLE001
            logger.warning("[model_source_provider] secret prefixes not registered: %s",
                           type(e).__name__)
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


async def prepare_create(agent_name: str, runtime: Optional[str], request) -> bool:
    """Decide, before a create builds the container env, whether the new agent
    starts on the source. False (and the provider is not asked) with no
    provider, a provider without the hook, a non-Claude runtime or the system
    agent. Raises :class:`ModelSourceCreateRefused` for the provider's named
    refusal and :class:`ModelSourceUnavailable` for any other failure."""
    if not _eligible(agent_name, runtime):
        return False
    hook = getattr(_provider, "prepare_create", None)
    if hook is None:
        return False
    try:
        return bool(await hook(agent_name, runtime or "claude-code", request))
    except Exception as e:  # noqa: BLE001
        status, code, message = (getattr(e, "status_code", None), getattr(e, "code", None),
                                 getattr(e, "message", None))
        if isinstance(status, int) and isinstance(code, str) and isinstance(message, str):
            raise ModelSourceCreateRefused(status, code, message) from None
        # Type only: the message can carry key material.
        logger.error("[model_source_provider] prepare_create failed for %s: %s",
                     agent_name, type(e).__name__)
        raise ModelSourceUnavailable(
            f"The model source could not be prepared for agent {agent_name}") from None


def abandon_create(agent_name: str) -> None:
    """A create the provider prepared failed. Logged, never raised: the
    rollback that calls this must go on."""
    hook = getattr(_provider, "abandon_create", None) if _provider is not None else None
    if hook is None:
        return
    try:
        hook(agent_name)
    except Exception as e:  # noqa: BLE001
        logger.error("[model_source_provider] abandon_create failed for %s: %s",
                     agent_name, type(e).__name__)


# --------------------------------------------------------------------------- #
# Which model a turn runs on (checkpoint 2)
# --------------------------------------------------------------------------- #
def _shown(value: str) -> str:
    """Bounded before it reaches the provider or an error body (#2796's cut)."""
    return value if len(value) <= 64 else value[:64] + "…"


def _resolve(agent_name: str, requested: Optional[str], *, stored: bool) -> Optional[str]:
    """The provider's answer, None when the agent is not on the source.
    ``InvalidModelError`` passes through; any other failure is logged and read
    as "no answer", so the caller keeps today's behaviour."""
    from services.model_catalog import InvalidModelError

    try:
        return _provider.resolve_model(agent_name, requested, stored=stored)
    except InvalidModelError:
        raise
    except Exception as e:  # noqa: BLE001
        logger.warning("[model_source_provider] resolve_model failed for %s: %s",
                       agent_name, type(e).__name__)
        return None


def validate_dispatch(agent_name: str, raw: Optional[str], runtime: Optional[str]) -> Optional[str]:
    """The dispatch gate for a model named on an interactive request.

    With no provider, or for an agent not on the source, this is exactly
    ``model_catalog.validate_dispatch_model``. For an agent on the source: blank
    inherits (None); any other value is the provider's to accept (a level) or
    refuse (``InvalidModelError`` with its sentence). A provider that fails lets
    the value through: the source itself stays the authority.
    """
    from services.model_catalog import validate_dispatch_model

    if not is_managed(agent_name, runtime):
        return validate_dispatch_model(raw, runtime=runtime)
    model = (raw or "").strip() or None
    if model is None:
        return None
    answer = _resolve(agent_name, _shown(model), stored=False)
    return answer if answer is not None else model


def stored_pin_model(agent_name: str, runtime: Optional[str], model: Optional[str]) -> Optional[str]:
    """A model read from a saved pin (schedule, loop, reminder) for one turn.

    Unchanged with no provider or off the source. On the source, the provider
    answers for a stored value: a level is kept, a model runs at the agent's
    level. A failed provider keeps the pin as it was.
    """
    if not model or not is_managed(agent_name, runtime):
        return model
    try:
        answer = _resolve(agent_name, model, stored=True)
    except Exception:  # noqa: BLE001 — a stored pin never fails its run here
        answer = None
    return answer if answer is not None else model


def managed_default_model(agent_name: str, runtime: Optional[str], stored: Optional[str]) -> Optional[str]:
    """The model a turn naming none runs on for an agent on the source, from the
    agent's stored default; None when the agent is not on it (or the provider
    gave no answer), so the resolver goes on as today."""
    if not is_managed(agent_name, runtime):
        return None
    try:
        return _resolve(agent_name, stored, stored=True)
    except Exception:  # noqa: BLE001
        return None


def on_other_choice(agent_name: str) -> None:
    """The agent was given another way to pay. Tell the provider; a failure is
    logged, never raised: the other choice already wins by precedence."""
    if _provider is None:
        return
    try:
        _provider.on_other_choice(agent_name)
    except Exception as e:  # noqa: BLE001
        logger.error("[model_source_provider] on_other_choice failed for %s: %s",
                     agent_name, type(e).__name__)


# --------------------------------------------------------------------------- #
# A refusal of the source, on the backend (checkpoint 5)
# --------------------------------------------------------------------------- #
# The agent answers 400 typed `model_source_refused` with the message
# "Model source refused the call (<status>, <code>): <sentence>" (status and
# code are "-" when absent). The callback and pull paths carry only that text,
# so it is the one contract all four paths read. The row stores
# "[model_source_refused] <sentence>", where the sentence is the provider's,
# written at once for every code (ruling T-9), or the source's own sentence.
REFUSED_TAG = "[model_source_refused]"
_REFUSAL_RE = re.compile(
    r"^\s*(?:\[[a-z_]+\]\s*)?Model source refused the call"
    r"(?:\s*\((\d{3}|-),\s*([a-z0-9_]{1,64}|-)\))?:\s*(.*)\Z",
    re.IGNORECASE | re.DOTALL,
)
_SENTENCE_MAX = 500


def parse_refusal(text: Optional[str]) -> Optional[Dict[str, object]]:
    """``{source_status, source_code, message}`` from the agent's refusal text,
    or None when the text is not one. A stored (tagged) text is not re-parsed."""
    if not text:
        return None
    match = _REFUSAL_RE.match(text)
    if not match:
        return None
    status, code, message = match.group(1), match.group(2), match.group(3)
    return {
        "source_status": int(status) if status and status != "-" else None,
        "source_code": code if code and code != "-" else None,
        "message": message.strip()[:_SENTENCE_MAX],
    }


def refusal_row_text(agent_name: str, text: str) -> str:
    """The error text a refused run stores: the tag, then the provider's words
    (or the source's sentence). Idempotent on an already-tagged text."""
    stripped = (text or "").lstrip()
    if stripped.lower().startswith(REFUSED_TAG):
        return stripped
    refusal = parse_refusal(text) or {"source_status": None, "source_code": None,
                                       "message": stripped[:_SENTENCE_MAX]}
    sentence = None
    describe = getattr(_provider, "describe_refusal", None) if _provider is not None else None
    if describe is not None:
        try:
            sentence = describe(agent_name, dict(refusal))
        except Exception as e:  # noqa: BLE001 — words are never worth a failed terminal
            logger.warning("[model_source_provider] describe_refusal failed for %s: %s",
                           agent_name, type(e).__name__)
            sentence = None
    if not isinstance(sentence, str) or not sentence.strip():
        sentence = str(refusal.get("message") or "")
    return f"{REFUSED_TAG} {sentence.strip()[:_SENTENCE_MAX]}".strip()


def refusal_sentence(text: str) -> str:
    """A stored text without its tag, for an answer to a caller."""
    stripped = (text or "").lstrip()
    if stripped.lower().startswith(REFUSED_TAG):
        return stripped[len(REFUSED_TAG):].strip()
    return stripped
