# Copyright The OpenTelemetry Authors
# SPDX-License-Identifier: Apache-2.0

"""
OpenTelemetry Anthropic Instrumentation
========================================

Instrumentation for the Anthropic Python SDK.

Usage
-----

.. code-block:: python

    from opentelemetry.instrumentation.genai.anthropic import (
        AnthropicInstrumentor,
    )
    import anthropic

    # Enable instrumentation
    AnthropicInstrumentor().instrument()

    # Use Anthropic client normally
    client = anthropic.Anthropic()
    response = client.messages.create(
        model="claude-3-5-sonnet-20241022",
        max_tokens=1024,
        messages=[{"role": "user", "content": "Hello!"}],
    )

Configuration
-------------

Message content capture can be enabled by setting the environment variable:
``OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=true``

API
---
"""

from collections.abc import Collection
from typing import Any

from opentelemetry.instrumentation.genai.anthropic.version import __version__
from opentelemetry.instrumentation.instrumentor import BaseInstrumentor
from opentelemetry.util.genai.completion_hook import load_completion_hook
from opentelemetry.util.genai.handler import TelemetryHandler
from opentelemetry.util.genai.patch import Patcher

from .package import _instruments
from .patch import (
    async_messages_create,
    async_messages_stream,
    async_response_context_manager_exit,
    messages_create,
    messages_stream,
    response_context_manager_exit,
)


def _is_parse_supported() -> bool:
    """Check if parse() is available on the Messages classes.

    Messages.parse() for structured outputs was added in a newer anthropic
    SDK release; create() and stream() are always present.
    """
    try:
        from anthropic.resources.messages import (  # pylint: disable=import-outside-toplevel
            AsyncMessages,
            Messages,
        )

        return hasattr(Messages, "parse") and hasattr(AsyncMessages, "parse")
    except ImportError:
        return False


def _is_beta_messages_supported() -> bool:
    """Check if beta Messages classes are available on the anthropic SDK."""
    try:
        from anthropic.resources.beta.messages import (  # pylint: disable=import-outside-toplevel
            AsyncMessages,
            Messages,
        )

        return (
            hasattr(Messages, "create")
            and hasattr(AsyncMessages, "create")
            and hasattr(Messages, "stream")
            and hasattr(AsyncMessages, "stream")
        )
    except (ImportError, AttributeError):
        return False


def _is_beta_parse_supported() -> bool:
    """Check if parse() is available on the beta Messages classes."""
    try:
        from anthropic.resources.beta.messages import (  # pylint: disable=import-outside-toplevel
            AsyncMessages,
            Messages,
        )

        return hasattr(Messages, "parse") and hasattr(AsyncMessages, "parse")
    except (ImportError, AttributeError):
        return False


class AnthropicInstrumentor(BaseInstrumentor):
    """An instrumentor for the Anthropic Python SDK.

    This instrumentor will automatically trace Anthropic API calls and
    optionally capture message content as events.
    """

    # Class-level, since BaseInstrumentor is a singleton whose __init__ re-runs
    # on every AnthropicInstrumentor() call.
    _patcher: Patcher = Patcher()

    def __init__(self) -> None:
        super().__init__()
        self._tracer = None
        self._logger = None
        self._meter = None

    # pylint: disable=no-self-use
    def instrumentation_dependencies(self) -> Collection[str]:
        return _instruments

    def _instrument(self, **kwargs: Any) -> None:
        """Enable Anthropic instrumentation.

        Args:
            **kwargs: Optional arguments
                - tracer_provider: TracerProvider instance
                - meter_provider: MeterProvider instance
                - logger_provider: LoggerProvider instance
        """
        tracer_provider = kwargs.get("tracer_provider")
        meter_provider = kwargs.get("meter_provider")
        logger_provider = kwargs.get("logger_provider")

        handler = TelemetryHandler(
            tracer_provider=tracer_provider,
            meter_provider=meter_provider,
            logger_provider=logger_provider,
            completion_hook=kwargs.get("completion_hook")
            or load_completion_hook(),
            instrumentation_scope_name=__package__,
            instrumentation_scope_version=__version__,
            content_capturing_mode=kwargs.get("content_capturing_mode"),
        )
        sync_create = messages_create(handler)
        async_create = async_messages_create(handler)
        sync_stream = messages_stream(handler)
        async_stream = async_messages_stream(handler)

        self._patcher.patch(
            "anthropic.resources.messages",
            "Messages.create",
            sync_create,
        )
        self._patcher.patch(
            "anthropic.resources.messages",
            "AsyncMessages.create",
            async_create,
        )
        self._patcher.patch(
            "anthropic.resources.messages",
            "Messages.stream",
            sync_stream,
        )
        self._patcher.patch(
            "anthropic.resources.messages",
            "AsyncMessages.stream",
            async_stream,
        )
        self._patcher.patch(
            "anthropic._response",
            "ResponseContextManager.__exit__",
            response_context_manager_exit,
        )
        self._patcher.patch(
            "anthropic._response",
            "AsyncResponseContextManager.__aexit__",
            async_response_context_manager_exit,
        )

        if _is_beta_messages_supported():
            self._patcher.patch(
                "anthropic.resources.beta.messages",
                "Messages.create",
                sync_create,
            )
            self._patcher.patch(
                "anthropic.resources.beta.messages",
                "AsyncMessages.create",
                async_create,
            )
            self._patcher.patch(
                "anthropic.resources.beta.messages",
                "Messages.stream",
                sync_stream,
            )
            self._patcher.patch(
                "anthropic.resources.beta.messages",
                "AsyncMessages.stream",
                async_stream,
            )
            if _is_beta_parse_supported():
                self._patcher.patch(
                    "anthropic.resources.beta.messages",
                    "Messages.parse",
                    sync_create,
                )
                self._patcher.patch(
                    "anthropic.resources.beta.messages",
                    "AsyncMessages.parse",
                    async_create,
                )

        # parse() wraps create() internally in the Anthropic SDK and returns a
        # parsed message whose telemetry-relevant fields match Message, so the
        # existing create() wrappers handle it correctly. It was added in a
        # newer SDK release, so only wrap it when present.
        if _is_parse_supported():
            self._patcher.patch(
                "anthropic.resources.messages",
                "Messages.parse",
                sync_create,
            )
            self._patcher.patch(
                "anthropic.resources.messages",
                "AsyncMessages.parse",
                async_create,
            )

    def _uninstrument(self, **kwargs: Any) -> None:
        """Disable Anthropic instrumentation.

        This removes all patches applied during instrumentation.
        """
        self._patcher.unpatch()
