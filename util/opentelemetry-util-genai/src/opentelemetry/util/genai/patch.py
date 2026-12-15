# Copyright The OpenTelemetry Authors
# SPDX-License-Identifier: Apache-2.0

"""Patching helpers for wrapt-based instrumentations."""

from __future__ import annotations

import inspect
from collections.abc import Callable
from typing import TYPE_CHECKING

if TYPE_CHECKING:

    class _FunctionWrapper:
        __wrapped__: object

    def _resolve_path(
        target: object, name: str
    ) -> tuple[object, str, object]: ...

    def _wrap_function_wrapper(
        target: object,
        name: str,
        wrapper: Callable[
            [
                Callable[..., object],
                object,
                tuple[object, ...],
                dict[str, object],
            ],
            object,
        ],
    ) -> _FunctionWrapper: ...

else:
    try:
        from wrapt import FunctionWrapper as _FunctionWrapper
        from wrapt import resolve_path as _resolve_path
        from wrapt import wrap_function_wrapper as _wrap_function_wrapper
    except ModuleNotFoundError as exc:
        raise ImportError(
            "opentelemetry.util.genai.patch requires the 'wrapt' extra. "
            "Install it with: pip install 'opentelemetry-util-genai[wrapt]'"
        ) from exc

_Key = tuple[int, str]


class Patcher:
    """Applies ``wrapt`` function wrappers with call-time dispatch.

    Keep one ``Patcher`` per instrumentor (for example as a class attribute on
    a singleton ``BaseInstrumentor``). Patched methods resolve their active
    wrapper from the patcher on every call, so bound methods or SDK-cached
    accessors (such as ``with_raw_response`` / ``with_streaming_response``)
    that outlive ``unpatch()`` pass calls through while uninstrumented and
    pick up the new wrapper after a later ``patch()``.
    """

    def __init__(self) -> None:
        self._wrappers: dict[_Key, Callable[..., object]] = {}
        self._patched: list[tuple[object, str, _FunctionWrapper]] = []

    def _dispatch(
        self, key: _Key
    ) -> Callable[
        [
            Callable[..., object],
            object,
            tuple[object, ...],
            dict[str, object],
        ],
        object,
    ]:
        def wrapped_if_active(
            wrapped: Callable[..., object],
            instance: object,
            args: tuple[object, ...],
            kwargs: dict[str, object],
        ) -> object:
            wrapper = self._wrappers.get(key)
            if wrapper is None:
                return wrapped(*args, **kwargs)
            return wrapper(wrapped, instance, args, kwargs)

        return wrapped_if_active

    def patch(
        self,
        target: object,
        name: str,
        wrapper: Callable[..., object],
    ) -> None:
        """Wrap ``name`` on ``target`` and record it for ``unpatch()``.

        ``target`` may be a module path string, module, class, or object, as
        accepted by ``wrapt.wrap_function_wrapper``. Calling ``patch()`` again
        for an already-patched target updates its active wrapper in place.
        """
        parent, attribute, _original = _resolve_path(target, name)
        key = (id(parent), attribute)
        if key in self._wrappers:
            self._wrappers[key] = wrapper
            return

        self._wrappers[key] = wrapper
        try:
            proxy = _wrap_function_wrapper(
                parent, attribute, self._dispatch(key)
            )
        except BaseException:
            self._wrappers.pop(key, None)
            raise
        self._patched.append((parent, attribute, proxy))

    def unpatch(self) -> None:
        """Disable all active wrappers and unwrap every patched target."""
        self._wrappers = {}
        patched = self._patched
        self._patched = []
        for parent, attribute, proxy in reversed(patched):
            current = inspect.getattr_static(parent, attribute, None)
            if current is proxy:
                setattr(parent, attribute, proxy.__wrapped__)
