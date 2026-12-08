"""流式 JSON 顶层字符串字段增量提取器。

用于 LLM 流式输出结构化 JSON 时，在 chunk 到达期间实时解码指定顶层
字符串字段（如 `thought` / `action_intent` / `speech` / `referee_result`）
的增量文本片段，正确处理跨 chunk 边界的转义序列与 `\\uXXXX` Unicode 转义。
"""

from __future__ import annotations

from collections.abc import Iterable

_SIMPLE_ESCAPES: dict[str, str] = {
    '"': '"',
    "\\": "\\",
    "/": "/",
    "b": "\b",
    "f": "\f",
    "n": "\n",
    "r": "\r",
    "t": "\t",
}


class StreamingJsonFieldExtractor:
    """增量状态机：仅提取根 JSON 对象中位于白名单内的字符串字段值。"""

    def __init__(self, target_fields: Iterable[str]) -> None:
        self._target_fields = frozenset(target_fields)
        self._started = False
        self._finished = False
        self._stack: list[str] = []
        self._expect_key = False
        self._current_key: str | None = None

        self._in_string = False
        self._string_role: str = "ignore"  # "key" | "value" | "ignore"
        self._escape = False
        self._unicode_buf: list[str] | None = None
        self._high_surrogate: int | None = None
        self._key_buf: list[str] = []

    def feed(self, chunk: str) -> list[tuple[str, str]]:
        """消费一个流式文本块，返回本块中解码出的 `(field, delta)` 列表。"""
        if not chunk or self._finished or not self._target_fields:
            return []

        deltas: list[tuple[str, str]] = []
        value_buf: list[str] = []
        active_field: str | None = (
            self._current_key
            if self._in_string and self._string_role == "value"
            else None
        )

        def flush_value() -> None:
            if active_field is not None and value_buf:
                deltas.append((active_field, "".join(value_buf)))
                value_buf.clear()

        def emit_char(ch: str) -> None:
            if self._string_role == "key":
                self._key_buf.append(ch)
            elif self._string_role == "value":
                value_buf.append(ch)

        def flush_pending_surrogate() -> None:
            if self._high_surrogate is not None:
                emit_char("\ufffd")
                self._high_surrogate = None

        for ch in chunk:
            if self._finished:
                break

            if not self._started:
                if ch == "{":
                    self._started = True
                    self._stack.append("{")
                    self._expect_key = True
                continue

            if self._in_string:
                if self._unicode_buf is not None:
                    if ch in "0123456789abcdefABCDEF":
                        self._unicode_buf.append(ch)
                        if len(self._unicode_buf) == 4:
                            code = int("".join(self._unicode_buf), 16)
                            self._unicode_buf = None
                            if 0xD800 <= code <= 0xDBFF:
                                flush_pending_surrogate()
                                self._high_surrogate = code
                            elif (
                                0xDC00 <= code <= 0xDFFF
                                and self._high_surrogate is not None
                            ):
                                full = (
                                    0x10000
                                    + ((self._high_surrogate - 0xD800) << 10)
                                    + (code - 0xDC00)
                                )
                                self._high_surrogate = None
                                emit_char(chr(full))
                            else:
                                flush_pending_surrogate()
                                emit_char(chr(code))
                        continue
                    # 非法 unicode 序列，尽力容错回退。
                    flush_pending_surrogate()
                    emit_char("\\u" + "".join(self._unicode_buf))
                    self._unicode_buf = None
                    # 当前字符继续按普通字符串字符处理。

                if self._escape:
                    self._escape = False
                    if ch == "u":
                        self._unicode_buf = []
                        continue
                    flush_pending_surrogate()
                    emit_char(_SIMPLE_ESCAPES.get(ch, ch))
                    continue

                if ch == "\\":
                    self._escape = True
                    continue

                if ch == '"':
                    flush_pending_surrogate()
                    if self._string_role == "key":
                        self._current_key = "".join(self._key_buf)
                        self._key_buf.clear()
                    elif self._string_role == "value":
                        flush_value()
                        active_field = None
                    self._in_string = False
                    self._string_role = "ignore"
                    continue

                flush_pending_surrogate()
                emit_char(ch)
                continue

            # 不在字符串内：解析结构字符。
            if ch == '"':
                self._in_string = True
                if len(self._stack) == 1 and self._stack[-1] == "{":
                    if self._expect_key:
                        self._string_role = "key"
                        self._key_buf.clear()
                    elif self._current_key in self._target_fields:
                        self._string_role = "value"
                        active_field = self._current_key
                    else:
                        self._string_role = "ignore"
                else:
                    self._string_role = "ignore"
                continue

            if ch == "{" or ch == "[":
                self._stack.append(ch)
                continue

            if ch == "}" or ch == "]":
                if self._stack:
                    self._stack.pop()
                if not self._stack:
                    self._finished = True
                continue

            if len(self._stack) == 1 and self._stack[-1] == "{":
                if ch == ":":
                    self._expect_key = False
                elif ch == ",":
                    self._expect_key = True
                    self._current_key = None

        flush_value()
        return deltas
