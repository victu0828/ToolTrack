"""中英文切換。

程式裡的介面文字一律寫成 tr("中文")。語言設為英文時，
從 i18n_en.EN 這張對照表查出英文；查不到就顯示原本的中文。
測試會檢查所有 tr("...") 都有對應的英文。
"""

from __future__ import annotations

from .i18n_en import EN

LANGUAGES = {"zh": "中文", "en": "English"}
_lang = "zh"


def set_language(lang: str) -> None:
    global _lang
    _lang = lang if lang in LANGUAGES else "zh"


def get_language() -> str:
    return _lang


def tr(text: str) -> str:
    if _lang == "en":
        return EN.get(text, text)
    return text
