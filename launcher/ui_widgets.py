#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Лёгкий zero-PIL виджет SketchButton (tk.Canvas) в стиле нарисованных от руки
бумажных кнопок / штампов The Binding of Isaac.
"""

from __future__ import annotations

import hashlib
import tkinter as tk

# Варианты кнопок: (fill, hover, border, text, inner_highlight, shadow)
_VARIANTS: dict[str, tuple[str, str, str, str, str | None, str]] = {
    "hero": ("#3d6b38", "#4b8245", "#234020", "#fffaf0", "#5f9658", "#b8aa99"),
    "ink": ("#3b2d27", "#513f37", "#1f1713", "#fff7ea", "#634f46", "#b8aa99"),
    "paper": ("#ebe1d2", "#e2d4be", "#877667", "#241c19", "#f8f2e8", "#c4b6a6"),
    "gold": ("#e5c573", "#eccf86", "#9a731f", "#221814", "#f5df9f", "#bfb09e"),
    "blood": ("#9a1d1d", "#b52626", "#5e0e0e", "#fffaf0", "#c43f3f", "#b8aa99"),
    "disabled": ("#e0d6c8", "#e0d6c8", "#b5a695", "#6b5c4f", None, "#d4c8b8"),
}


class SketchButton(tk.Canvas):
    """Тактильная кнопка-клочок бумаги с органическими краями, тенью и продавливанием."""

    def __init__(
        self,
        parent,
        text: str = "",
        command=None,
        variant: str = "paper",
        height: int = 30,
        width: int | None = None,
        font_family: str = "IsaacTeamMeat",
        font_size: int = 13,
        icon: tk.PhotoImage | None = None,
        state: str = "normal",
        bg: str = "#f2ece2",
        **kwargs,
    ):
        cw = width if width is not None else 120
        super().__init__(
            parent,
            width=cw,
            height=height,
            bg=bg,
            highlightthickness=0,
            bd=0,
            cursor="hand2" if state != "disabled" else "arrow",
            **kwargs,
        )
        self._text = text
        self._command = command
        self._variant = variant if variant in _VARIANTS else "paper"
        self._btn_height = height
        self._btn_width = width
        self._font_family = font_family
        self._font_size = font_size
        self._icon = icon
        self._state = state
        self._bg = bg

        self._hovered = False
        self._pressed = False
        self._seed = int(hashlib.md5(text.encode("utf-8", errors="ignore")).hexdigest()[:8], 16)

        self.bind("<Configure>", self._on_configure)
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)
        self._redraw()

    def configure(self, cnf=None, **kw):
        need_redraw = False
        if isinstance(cnf, dict):
            kw = {**cnf, **kw}
        for key, attr in (
            ("text", "_text"),
            ("command", "_command"),
            ("variant", "_variant"),
            ("icon", "_icon"),
            ("state", "_state"),
            ("font_family", "_font_family"),
            ("font_size", "_font_size"),
        ):
            if key in kw:
                val = kw.pop(key)
                if key == "variant" and val not in _VARIANTS:
                    val = "paper"
                setattr(self, attr, val)
                need_redraw = True
        if "bg" in kw:
            self._bg = kw["bg"]
            need_redraw = True
        if "width" in kw:
            self._btn_width = kw["width"]
            need_redraw = True
        if "height" in kw:
            self._btn_height = kw["height"]
            need_redraw = True
        if kw:
            super().configure(**kw)
        super().configure(cursor="hand2" if self._state != "disabled" else "arrow")
        if need_redraw:
            self._redraw()

    config = configure

    def _on_configure(self, _evt=None):
        self._redraw()

    def _on_enter(self, _evt=None):
        if self._state == "disabled":
            return
        self._hovered = True
        self._redraw()

    def _on_leave(self, _evt=None):
        self._hovered = False
        self._pressed = False
        self._redraw()

    def _on_press(self, _evt=None):
        if self._state == "disabled":
            return
        self._pressed = True
        self._redraw()

    def _on_release(self, evt):
        was_pressed = self._pressed
        self._pressed = False
        if self._state == "disabled":
            self._redraw()
            return
        rw = self.winfo_width()
        rh = self.winfo_height()
        w = rw if rw > 1 else (self._btn_width or 120)
        h = rh if rh > 1 else self._btn_height
        inside = 0 <= evt.x <= w and 0 <= evt.y <= h
        self._redraw()
        if was_pressed and inside and self._command:
            self._command()

    def _jitter(self, idx: int, amp: float = 1.1) -> float:
        v = ((self._seed >> ((idx * 3) & 23)) & 0x7) / 7.0  # 0..1
        return (v - 0.5) * 2.0 * amp

    def _paper_poly(self, x0: float, y0: float, x1: float, y1: float, dx: float = 0.0, dy: float = 0.0) -> list[float]:
        """Мягко-рваный многоугольник бумажной кнопки без острых цифровых углов."""
        c = 3.0  # срезанный уголок
        mx = (x0 + x1) * 0.5
        q1x = x0 + (x1 - x0) * 0.28
        q2x = x0 + (x1 - x0) * 0.72
        my = (y0 + y1) * 0.5
        pts = [
            (x0 + c, y0 + self._jitter(0, 0.7)),
            (q1x, y0 + self._jitter(1, 0.9)),
            (mx, y0 + self._jitter(2, 0.7)),
            (q2x, y0 + self._jitter(3, 0.9)),
            (x1 - c, y0 + self._jitter(4, 0.7)),
            (x1, y0 + c),
            (x1 + self._jitter(5, 0.8), my),
            (x1, y1 - c),
            (x1 - c, y1 + self._jitter(6, 0.7)),
            (q2x, y1 + self._jitter(7, 0.9)),
            (mx, y1 + self._jitter(8, 0.7)),
            (q1x, y1 + self._jitter(9, 0.9)),
            (x0 + c, y1 + self._jitter(10, 0.7)),
            (x0, y1 - c),
            (x0 + self._jitter(11, 0.8), my),
            (x0, y0 + c),
        ]
        out: list[float] = []
        for px, py in pts:
            out.append(px + dx)
            out.append(py + dy)
        return out

    def _redraw(self):
        self.delete("all")
        w = self.winfo_width()
        h = self.winfo_height()
        if w < 12:
            w = self._btn_width or 120
        if h < 12:
            h = self._btn_height

        is_dis = self._state == "disabled"
        var_key = "disabled" if is_dis else self._variant
        fill, hover_fill, border, txt_color, hi_color, shadow = _VARIANTS[var_key]
        active_fill = hover_fill if (self._hovered and not is_dis) else fill

        # Оставляем запас под мягкую тень (+2px справа/снизу)
        x0, y0 = 1.5, 1.5
        x1, y1 = w - 3.5, h - 3.5
        if x1 <= x0 + 6 or y1 <= y0 + 6:
            return

        ox, oy = (1.0, 2.0) if (self._pressed and not is_dis) else (0.0, 0.0)

        # Тень (скрыта при нажатии)
        if not self._pressed and not is_dis:
            sh_pts = self._paper_poly(x0, y0, x1, y1, dx=2.0, dy=2.0)
            self.create_polygon(sh_pts, fill=shadow, outline="", smooth=False)

        # Основной корпус бумажной кнопки
        body_pts = self._paper_poly(x0, y0, x1, y1, dx=ox, dy=oy)
        self.create_polygon(body_pts, fill=active_fill, outline=border, width=1, smooth=False)

        # Верхний светлый блик (штрих карандаша / восковой штамп)
        if hi_color and not is_dis:
            self.create_line(x0 + 6 + ox, y0 + 2.5 + oy, x1 - 7 + ox, y0 + 2.5 + oy, fill=hi_color, width=1)

        # Акцентный надрез-загиб на правом верхнем углу для бумажных кнопок
        if var_key == "paper" and not is_dis:
            self.create_line(x1 - 7 + ox, y0 + 1 + oy, x1 - 2 + ox, y0 + 6 + oy, fill="#b7a794", width=1)

        # Центрированный текст + опциональная пиксельная иконка
        cx = (x0 + x1) * 0.5 + ox
        cy = (y0 + y1) * 0.5 + oy
        fnt = (self._font_family, self._font_size)
        if self._icon is not None:
            iw = self._icon.width()
            gap = 5
            tid = self.create_text(0, 0, text=self._text, font=fnt, fill=txt_color, anchor="w")
            bb = self.bbox(tid)
            tw = (bb[2] - bb[0]) if bb else 0
            total_w = iw + (gap + tw if self._text else 0)
            start_x = cx - total_w * 0.5
            self.create_image(start_x + iw * 0.5, cy, image=self._icon)
            if self._text:
                self.coords(tid, start_x + iw + gap, cy)
            else:
                self.delete(tid)
        else:
            self.create_text(cx, cy, text=self._text, font=fnt, fill=txt_color, anchor="center")
