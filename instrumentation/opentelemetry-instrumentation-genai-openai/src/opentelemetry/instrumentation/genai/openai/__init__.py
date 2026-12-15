# Copyright The OpenTelemetry Authors
# SPDX-License-Identifier: Apache-2.0

"""
OpenAI client instrumentation supporting `openai`_, it can be enabled by
using ``OpenAIInstrumentor``.

.. _openai: https://pypi.org/project/openai/

Usage
-----

.. code:: python

    from openai import OpenAI
    from opentelemetry.instrumentation.genai.openai import OpenAIInstrumentor

    OpenAIInstrumentor().instrument()

    client = OpenAI()
    response = client.chat.completions.create(
        model="gpt-4o-mini",
        messages=[
            {"role": "user", "content": "Write a short poem on open telemetry."},
        ],
    )

Configuration
-------------

This instrumentation emits telemetry using the latest GenAI semantic
conventions and does not capture prompt or completion content by default.
Behavior is controlled via environment variables:

- ``OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT`` - enable capture of
    prompts, completions, tool arguments, and return values. Supported values
    are ``span_only``, ``event_only``, and ``span_and_event``.
- ``OTEL_INSTRUMENTATION_GENAI_COMPLETION_HOOK=upload`` together with
  ``OTEL_INSTRUMENTATION_GENAI_UPLOAD_BASE_PATH=<fsspec-uri>`` - upload
  prompts and completions to an ``fsspec``-compatible destination
  (local filesystem, ``gs://``, ``s3://``, etc.) and record reference URIs as
  ``gen_ai.input.messages.ref`` / ``gen_ai.output.messages.ref`` attributes.
  Inline content is not captured unless
  ``OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT`` is also set.

See the `opentelemetry-util-genai README
<https://github.com/open-telemetry/opentelemetry-python-contrib/blob/main/util/opentelemetry-util-genai/README.rst>`_
for the full list of GenAI configuration variables.

A custom ``CompletionHook`` implementation can also be passed programmatically::

    OpenAIInstrumentor().instrument(completion_hook=my_hook)

When provided, this takes precedence over the hook resolved from
``OTEL_INSTRUMENTATION_GENAI_COMPLETION_HOOK``.

API
---
"""

from collections.abc import Collection
from importlib import import_module

from opentelemetry.instrumentation.genai.openai.package import _instruments
from opentelemetry.instrumentation.genai.openai.version import __version__
from opentelemetry.instrumentation.instrumentor import BaseInstrumentor
from opentelemetry.util.genai.completion_hook import load_completion_hook
from opentelemetry.util.genai.handler import (
    TelemetryHandler,
)
from opentelemetry.util.genai.patch import Patcher

from .patch import (
    async_chat_completions_create_v_new,
    async_chat_completions_stream,
    async_completions_create,
    async_embeddings_create,
    chat_completions_create_v_new,
    chat_completions_stream,
    completions_create,
    embeddings_create,
)
from .patch_responses import (
    async_responses_create,
    async_responses_retrieve,
    async_responses_stream,
    responses_create,
    responses_retrieve,
    responses_stream,
)


def _is_parse_supported():
    """Check if the parse() method is available on the Completions class.

    The parse() method for structured outputs was added in openai >= 1.40.0.
    """
    try:
        from openai.resources.chat.completions import (  # pylint: disable=import-outside-toplevel
            Completions,
        )

        return hasattr(Completions, "parse")
    except ImportError:
        return False


def _is_stream_supported() -> bool:
    """Check if the stream() helper is available on the Completions class."""
    try:
        from openai.resources.chat.completions import (  # pylint: disable=import-outside-toplevel
            Completions,
        )

        return hasattr(Completions, "stream")
    except ImportError:
        return False


def _is_responses_parse_supported() -> bool:
    """Check if parse() is available on the Responses class."""
    try:
        from openai.resources.responses.responses import (  # pylint: disable=import-outside-toplevel
            Responses,
        )

        return hasattr(Responses, "parse")
    except ImportError:
        return False


class OpenAIInstrumentor(BaseInstrumentor):
    # BaseInstrumentor is a singleton and __init__ re-runs on the existing
    # instance, so the patcher lives on the class instead of in __init__.
    _patcher: Patcher = Patcher()

    def instrumentation_dependencies(self) -> Collection[str]:
        return _instruments

    def _instrument(self, **kwargs):
        """Enable OpenAI instrumentation."""

        tracer_provider = kwargs.get("tracer_provider")
        logger_provider = kwargs.get("logger_provider")
        meter_provider = kwargs.get("meter_provider")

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

        chat_create = chat_completions_create_v_new(handler)
        async_chat_create = async_chat_completions_create_v_new(handler)

        self._patcher.patch(
            "openai.resources.chat.completions",
            "Completions.create",
            chat_create,
        )
        self._patcher.patch(
            "openai.resources.chat.completions",
            "AsyncCompletions.create",
            async_chat_create,
        )
        self._patcher.patch(
            "openai.resources.completions",
            "Completions.create",
            completions_create(handler),
        )
        self._patcher.patch(
            "openai.resources.completions",
            "AsyncCompletions.create",
            async_completions_create(handler),
        )
        self._patcher.patch(
            "openai.resources.embeddings",
            "Embeddings.create",
            embeddings_create(handler),
        )
        self._patcher.patch(
            "openai.resources.embeddings",
            "AsyncEmbeddings.create",
            async_embeddings_create(handler),
        )

        # parse() wraps create() internally in the OpenAI SDK and returns a
        # ParsedChatCompletion. The telemetry-relevant fields (model, usage,
        # choices, finish_reason) are identical to ChatCompletion, so the
        # existing create() wrappers handle it correctly.
        if _is_parse_supported():
            self._patcher.patch(
                "openai.resources.chat.completions",
                "Completions.parse",
                chat_create,
            )
            self._patcher.patch(
                "openai.resources.chat.completions",
                "AsyncCompletions.parse",
                async_chat_create,
            )

        # stream() enters by calling the instrumented create(), which owns
        # the span; these only forward caller exceptions to it.
        if _is_stream_supported():
            self._patcher.patch(
                "openai.resources.chat.completions",
                "Completions.stream",
                chat_completions_stream,
            )
            self._patcher.patch(
                "openai.resources.chat.completions",
                "AsyncCompletions.stream",
                async_chat_completions_stream,
            )

        responses_module = _get_responses_module()
        if responses_module is not None:
            sync_responses_create = responses_create(handler)
            async_responses_create_wrapper = async_responses_create(handler)

            self._patcher.patch(
                "openai.resources.responses.responses",
                "Responses.create",
                sync_responses_create,
            )
            self._patcher.patch(
                "openai.resources.responses.responses",
                "Responses.stream",
                responses_stream(handler),
            )
            self._patcher.patch(
                "openai.resources.responses.responses",
                "AsyncResponses.create",
                async_responses_create_wrapper,
            )
            self._patcher.patch(
                "openai.resources.responses.responses",
                "AsyncResponses.stream",
                async_responses_stream(handler),
            )

            # retrieve() fetches a stored response by id. No inference happens
            # and no tokens are consumed, so it is traced as a fetch_response
            # operation rather than through the create wrappers.
            self._patcher.patch(
                "openai.resources.responses.responses",
                "Responses.retrieve",
                responses_retrieve(handler),
            )
            self._patcher.patch(
                "openai.resources.responses.responses",
                "AsyncResponses.retrieve",
                async_responses_retrieve(handler),
            )

            # parse() does not go through the instrumented create().
            if _is_responses_parse_supported():
                self._patcher.patch(
                    "openai.resources.responses.responses",
                    "Responses.parse",
                    sync_responses_create,
                )
                self._patcher.patch(
                    "openai.resources.responses.responses",
                    "AsyncResponses.parse",
                    async_responses_create_wrapper,
                )

    def _uninstrument(self, **kwargs):
        self._patcher.unpatch()


def _get_responses_module():
    try:
        return import_module("openai.resources.responses.responses")
    except ImportError:
        return None
