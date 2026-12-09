"""V2.0 M22 多舞台细粒度锁：scene_lock(scene_id) + world_lock()。

固定加锁顺序：
1. Level 1: `scene_lock(scene_id)`（同时锁定多场景时按 `scene_id` 升序）
2. Level 2: `world_lock()`

推演 / 结算的耗时 LLM 调用期间仅持有本场景的 `scene_lock`，不同场景可并行推进；
仅在落盘提交或修改世界级状态时短暂获取 `world_lock()`。运行时按当前 asyncio Task
追踪持锁栈，任何违背锁顺序的嵌套加锁会立即抛出 `RuntimeError` 以防死锁。
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Sequence
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from typing import Any


class SceneLocks:
    """多舞台并发锁管理器。"""

    def __init__(self) -> None:
        self._world_lock = asyncio.Lock()
        self._scene_locks: dict[str, asyncio.Lock] = {}
        self._held_scenes: dict[asyncio.Task[Any], list[str]] = {}
        self._holding_world: set[asyncio.Task[Any]] = set()

    @staticmethod
    def _current_task() -> asyncio.Task[Any] | None:
        try:
            return asyncio.current_task()
        except RuntimeError:
            return None

    def held_locks_for_current_task(self) -> tuple[tuple[str, ...], bool]:
        """返回当前协程任务已持有的 `(scene_ids, holding_world)`，便于测试观测。"""
        task = self._current_task()
        if task is None:
            return ((), False)
        return (
            tuple(self._held_scenes.get(task, ())),
            task in self._holding_world,
        )

    @asynccontextmanager
    async def scene_lock(self, scene_id: str) -> AsyncIterator[None]:
        """获取指定场景的细粒度异步锁（Level 1）。"""
        task = self._current_task()
        if task is not None:
            if task in self._holding_world:
                raise RuntimeError(
                    "锁顺序违规：持有 world_lock 时禁止获取 scene_lock"
                )
            held = self._held_scenes.get(task, [])
            if held and scene_id <= held[-1]:
                raise RuntimeError(
                    "锁顺序违规：scene_lock 必须按 scene_id 严格升序获取"
                    f"（已持 {held[-1]}，请求 {scene_id}）"
                )

        lock = self._scene_locks.setdefault(scene_id, asyncio.Lock())
        await lock.acquire()
        if task is not None:
            self._held_scenes.setdefault(task, []).append(scene_id)
        try:
            yield
        finally:
            if task is not None:
                held_list = self._held_scenes.get(task)
                if held_list:
                    if held_list[-1] == scene_id:
                        held_list.pop()
                    elif scene_id in held_list:
                        held_list.remove(scene_id)
                    if not held_list:
                        self._held_scenes.pop(task, None)
            lock.release()

    @asynccontextmanager
    async def scene_locks(
        self, scene_ids: Sequence[str]
    ) -> AsyncIterator[None]:
        """按 scene_id 升序依次获取多场景锁，杜绝交叉加锁死锁。"""
        ordered = sorted(dict.fromkeys(scene_ids))
        acquired: list[tuple[str, asyncio.Lock]] = []
        task = self._current_task()
        if task is not None and task in self._holding_world and ordered:
            raise RuntimeError(
                "锁顺序违规：持有 world_lock 时禁止获取 scene_lock"
            )
        if task is not None and ordered:
            held = self._held_scenes.get(task, [])
            if held and ordered[0] <= held[-1]:
                raise RuntimeError(
                    "锁顺序违规：scene_lock 必须按 scene_id 严格升序获取"
                    f"（已持 {held[-1]}，请求 {ordered[0]}）"
                )
        try:
            for sid in ordered:
                lock = self._scene_locks.setdefault(sid, asyncio.Lock())
                await lock.acquire()
                acquired.append((sid, lock))
                if task is not None:
                    self._held_scenes.setdefault(task, []).append(sid)
            yield
        finally:
            for sid, lock in reversed(acquired):
                if task is not None:
                    held_list = self._held_scenes.get(task)
                    if held_list:
                        if held_list[-1] == sid:
                            held_list.pop()
                        elif sid in held_list:
                            held_list.remove(sid)
                        if not held_list:
                            self._held_scenes.pop(task, None)
                lock.release()

    @asynccontextmanager
    async def world_lock(self) -> AsyncIterator[None]:
        """获取世界级提交锁（Level 2）。"""
        task = self._current_task()
        if task is not None and task in self._holding_world:
            raise RuntimeError("锁顺序违规：禁止重入 world_lock")
        await self._world_lock.acquire()
        if task is not None:
            self._holding_world.add(task)
        try:
            yield
        finally:
            if task is not None:
                self._holding_world.discard(task)
            self._world_lock.release()

    def write_lock(self) -> AbstractAsyncContextManager[None]:
        """向后兼容别名：等同于 `world_lock()`。"""
        return self.world_lock()
