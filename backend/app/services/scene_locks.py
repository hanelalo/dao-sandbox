"""数据目录级写锁：串行化所有会落盘的业务操作。

V1 为单机单用户应用。LLM 调用可能持续数秒，若不同时锁住
`next_turn / settle / timeskip / PATCH`，服务结束时会用开始时的旧副本
覆盖用户在 X 光面板中的手动修改。使用一把全局写锁换取确定性，
代价是写操作串行（前端本身也要求等待当前轮 `turn_done`）。
"""

from __future__ import annotations

import asyncio


class SceneLocks:
    """保留类名以兼容服务构造；实际提供一把全局异步写锁。"""

    def __init__(self) -> None:
        self._write_lock = asyncio.Lock()

    def write_lock(self) -> asyncio.Lock:
        return self._write_lock
