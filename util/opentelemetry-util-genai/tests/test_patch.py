# Copyright The OpenTelemetry Authors
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

import asyncio
import sys
import types

import wrapt

from opentelemetry.util.genai.patch import Patcher


def _tag_wrapper(tag: str, log: list[str]):
    def wrapper(wrapped, instance, args, kwargs):
        log.append(tag)
        return wrapped(*args, **kwargs)

    return wrapper


def _async_tag_wrapper(tag: str, log: list[str]):
    async def wrapper(wrapped, instance, args, kwargs):
        log.append(tag)
        return await wrapped(*args, **kwargs)

    return wrapper


def test_patch_unpatch_repatch_with_cached_method():
    class Client:
        def call(self, value: int) -> int:
            return value + 1

    log: list[str] = []
    patcher = Patcher()
    client = Client()

    patcher.patch(Client, "call", _tag_wrapper("v1", log))
    cached = client.call
    assert cached(1) == 2
    assert log == ["v1"]

    log.clear()
    patcher.unpatch()
    assert cached(1) == 2
    assert client.call(1) == 2
    assert log == []

    patcher.patch(Client, "call", _tag_wrapper("v2", log))
    assert cached(1) == 2
    assert client.call(1) == 2
    assert log == ["v2", "v2"]

    patcher.unpatch()


def test_patch_async_cached_method():
    class AsyncClient:
        async def call(self, value: int) -> int:
            return value + 1

    log: list[str] = []
    patcher = Patcher()
    client = AsyncClient()

    patcher.patch(AsyncClient, "call", _async_tag_wrapper("v1", log))
    cached = client.call
    assert asyncio.run(cached(1)) == 2
    assert log == ["v1"]

    log.clear()
    patcher.unpatch()
    assert asyncio.run(cached(1)) == 2
    assert log == []

    patcher.patch(AsyncClient, "call", _async_tag_wrapper("v2", log))
    assert asyncio.run(cached(1)) == 2
    assert log == ["v2"]

    patcher.unpatch()


def test_patch_classmethod_and_staticmethod():
    class Service:
        @classmethod
        def cm(cls, x: int) -> tuple[str, int]:
            return (cls.__name__, x)

        @staticmethod
        def sm(x: int) -> int:
            return x * 2

    log: list[str] = []
    patcher = Patcher()
    patcher.patch(Service, "cm", _tag_wrapper("cm", log))
    patcher.patch(Service, "sm", _tag_wrapper("sm", log))

    assert Service.cm(3) == ("Service", 3)
    assert Service.sm(3) == 6
    assert log == ["cm", "sm"]

    log.clear()
    patcher.unpatch()
    assert Service.cm(3) == ("Service", 3)
    assert Service.sm(3) == 6
    assert log == []
    assert isinstance(Service.__dict__["cm"], classmethod)
    assert isinstance(Service.__dict__["sm"], staticmethod)


def test_patch_by_module_path_string():
    mod_name = "_test_patcher_synthetic_mod"
    mod = types.ModuleType(mod_name)

    class Target:
        def run(self) -> str:
            return "ok"

    setattr(mod, "Target", Target)
    sys.modules[mod_name] = mod
    try:
        log: list[str] = []
        patcher = Patcher()
        patcher.patch(mod_name, "Target.run", _tag_wrapper("mod", log))
        assert Target().run() == "ok"
        assert log == ["mod"]

        log.clear()
        patcher.unpatch()
        assert Target().run() == "ok"
        assert log == []
    finally:
        sys.modules.pop(mod_name, None)


def test_patch_twice_updates_wrapper_without_double_wrapping():
    class Client:
        def call(self) -> str:
            return "ok"

    log: list[str] = []
    patcher = Patcher()
    patcher.patch(Client, "call", _tag_wrapper("v1", log))
    patcher.patch(Client, "call", _tag_wrapper("v2", log))

    assert Client().call() == "ok"
    assert log == ["v2"]

    log.clear()
    patcher.unpatch()
    assert Client().call() == "ok"
    assert log == []


def test_unpatch_preserves_outer_wrapper():
    class Client:
        def call(self) -> str:
            return "ok"

    log: list[str] = []
    patcher = Patcher()
    patcher.patch(Client, "call", _tag_wrapper("ours", log))
    wrapt.wrap_function_wrapper(Client, "call", _tag_wrapper("outer", log))

    assert Client().call() == "ok"
    assert log == ["outer", "ours"]

    log.clear()
    patcher.unpatch()
    assert Client().call() == "ok"
    assert log == ["outer"]
