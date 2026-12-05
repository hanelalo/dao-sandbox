"""秘密匹配的共享文本归一化。

只用于“是否命中秘密”的判断，绝不改写实际存储/展示的内容。归一化目标：
1. Unicode NFKC，统一全角/半角；
2. casefold，统一大小写（含英文）；
3. 移除空白（含换行、全角空格）；
4. 移除所有 Unicode 标点（CJK/ASCII 逗号、句号、括号、引号等）；
5. 移除 Unicode 控制/格式字符（零宽空格、软连字符、BOM、word joiner 等，
   类别 Cc/Cf/Cs/Co/Cn）。这些字符肉眼不可见，是常见的秘密绕过手段。

这样可以把“拆到不同字段、插入空格、替换中英文标点、改变大小写、插入
零宽字符”的规避方式归一为同一子串。为避免误伤，调用方仍需保留短语
长度阈值；对极短的纯拉丁短语可能出现过度匹配（安全侧失败，不会泄露），
如遇误伤应改写触发条件/奖励或提高短语长度。
"""

from __future__ import annotations

import unicodedata


def normalize_secret_text(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", value).casefold()
    return "".join(
        char
        for char in normalized
        if not char.isspace()
        and not unicodedata.category(char).startswith("P")
        and not unicodedata.category(char).startswith("C")
    )


def contains_secret(text: str, phrase: str) -> bool:
    needle = normalize_secret_text(phrase)
    if not needle:
        return False
    return needle in normalize_secret_text(text)


def entry_match_surfaces(
    title: str,
    keywords: list[str] | tuple[str, ...],
    content: str,
) -> list[tuple[str, str]]:
    """返回需要做秘密匹配的字段与拼接面。

    `title+keywords+content` 的无分隔与带分隔两种拼接都要检查，防止把
    一个秘密拆到多个字段后绕过逐字段检查。
    """
    surfaces: list[tuple[str, str]] = [
        ("title", title),
        *[
            (f"keyword[{index}]", keyword)
            for index, keyword in enumerate(keywords)
        ],
        ("content", content),
    ]
    joined_parts = [title, *keywords, content]
    surfaces.append(("title+keywords+content", "".join(joined_parts)))
    surfaces.append(
        ("title + keywords + content", "\n".join(joined_parts))
    )
    return surfaces
