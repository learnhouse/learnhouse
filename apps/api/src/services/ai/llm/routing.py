"""Model routing hook.

Core builds every text model through ``provider.build_model``. Without a model
builder the model is the one the caller asked for, on the configured provider.
A builder (the Enterprise Edition registers one) can hand back another model
for the call's AI feature, for example the request sent through a gateway on a
model picked for that feature, with the configured provider as its backup.

The feature is read from the active AI credit meter (every metered call names
its feature), so call sites don't change. A caller with no meter can pass
``feature=`` to ``build_model`` explicitly.

A builder returns ``None`` to leave a call on the configured provider, and a
builder that raises is ignored, so routing is safe to switch on and off.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Callable, Optional

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RoutedModel:
    """A model a builder chose for one call."""

    # The Pydantic AI model to run (unmetered; core wraps it for AI credits).
    model: Any
    # Name the call is billed under when the response doesn't name its model.
    price_name: str


# (model_name, feature) -> RoutedModel, or None to keep the configured provider.
ModelBuilder = Callable[[str, Optional[str]], Optional[RoutedModel]]

_builder: Optional[ModelBuilder] = None


def set_model_builder(builder: Optional[ModelBuilder]) -> None:
    """Install (or remove with ``None``) the process-wide model builder."""
    global _builder
    _builder = builder


def get_model_builder() -> Optional[ModelBuilder]:
    return _builder


def active_feature() -> Optional[str]:
    """The feature key of the AI charge that covers the current call, if any."""
    from src.services.ai.metering import current_meter

    meter = current_meter()
    return meter.feature if meter is not None else None


def build_routed_model(model_name: str, feature: Optional[str] = None) -> Optional[RoutedModel]:
    """The builder's model for ``feature`` (default: the active meter's), or None."""
    builder = _builder
    if builder is None:
        return None
    key = feature or active_feature()
    try:
        return builder(model_name, key)
    except Exception:
        # A broken builder must never take AI down: use the configured provider.
        logger.warning("ai-routing: model builder failed for %s; using %s", key, model_name, exc_info=True)
        return None
