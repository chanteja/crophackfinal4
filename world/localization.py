"""
world/localization.py — the Localization Layer ("all languages").

Config-driven i18n: message catalogues per language, locale-aware number and
currency formatting (Western vs Indian digit grouping, decimal/thousands
separators, symbol position), and right-to-left support. ``translate`` resolves
a key in the target language, falls back to English, then to the raw key — so a
partially-translated locale still works. Adding a language is adding a
``locales/<lang>.yaml`` file — no code change.
"""

from __future__ import annotations

from typing import Any, Optional

from world.config_loader import list_dir, load_file

_FALLBACK = "en"


class Localization:
    def __init__(self, config_dir: Optional[str] = None) -> None:
        self.locales: dict[str, dict] = {}
        for path in list_dir("locales", config_dir):
            data = load_file(path)
            self.locales[path.stem] = data

    # ── translation ───────────────────────────────────────────────────────
    def translate(self, key: str, lang: str = "en", **params) -> str:
        msg = self._lookup(key, lang)
        if msg is None:
            msg = self._lookup(key, _FALLBACK)
        if msg is None:
            return key
        try:
            return msg.format(**params)
        except (KeyError, IndexError):
            return msg

    def _lookup(self, key: str, lang: str) -> Optional[str]:
        loc = self.locales.get(lang)
        return (loc.get("messages", {}).get(key)) if loc else None

    def available(self) -> list[str]:
        return sorted(self.locales.keys())

    def is_rtl(self, lang: str) -> bool:
        return bool(self._meta(lang).get("rtl", False))

    def _meta(self, lang: str) -> dict:
        return (self.locales.get(lang) or self.locales.get(_FALLBACK, {})).get("meta", {})

    # ── number / currency formatting ─────────────────────────────────────
    def format_number(self, value: float, lang: str = "en",
                      decimals: int = 2) -> str:
        m = self._meta(lang)
        dec_sep = m.get("decimal", ".")
        thou_sep = m.get("thousands", ",")
        grouping = m.get("grouping", "western")
        neg = value < 0
        s = f"{abs(value):.{decimals}f}"
        int_part, _, frac = s.partition(".")
        grouped = (self._group_indian(int_part) if grouping == "indian"
                   else self._group_western(int_part))
        grouped = grouped.replace(",", thou_sep)
        out = grouped + (dec_sep + frac if decimals > 0 else "")
        return ("-" + out) if neg else out

    @staticmethod
    def _group_western(digits: str) -> str:
        return f"{int(digits):,}"

    @staticmethod
    def _group_indian(digits: str) -> str:
        if len(digits) <= 3:
            return digits
        head, tail = digits[:-3], digits[-3:]
        parts = []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        return ",".join(parts) + "," + tail

    def format_currency(self, value: float, code: str, lang: str = "en",
                        symbol: Optional[str] = None) -> str:
        m = self._meta(lang)
        sym = symbol or _CURRENCY_SYMBOL.get(code, code + " ")
        num = self.format_number(value, lang, decimals=2)
        return f"{num} {sym}" if m.get("currency_symbol_pos") == "after" else f"{sym}{num}"


_CURRENCY_SYMBOL = {"USD": "$", "INR": "₹", "EUR": "€", "GBP": "£", "BRL": "R$",
                    "KES": "KSh ", "NGN": "₦", "IDR": "Rp ", "CNY": "¥",
                    "THB": "฿", "EGP": "E£"}
