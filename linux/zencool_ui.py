#!/usr/bin/env python3
"""ZenCool UI para Linux (GTK4 + Libadwaita + Cairo + StatusNotifierItem).

Replica fielmente la interfaz oscura matte, las animaciones y el editor gráfico
de perfiles de curva de ZenCool Windows, integrado de forma nativa con GNOME/Wayland.
"""

from __future__ import annotations

import math
import sys
import threading
import time
from typing import Callable, List, Optional, Tuple

import cairo
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from zencool_common import (
    CurvePoint,
    CurveProfile,
    FanMode,
    default_curve,
    default_profiles,
    evaluate_curve,
    max75_curve,
    parse_profiles,
    send_ipc_command,
    serialize_profiles,
)
from zencool_tray import ZenCoolTrayIcon

# Paleta exacta de ZenCool
BG_DARK = (18 / 255, 18 / 255, 20 / 255)
BORDER_DARK = (42 / 255, 42 / 255, 46 / 255)
CARD_BG = (28 / 255, 28 / 255, 32 / 255)
CARD_BORDER = (44 / 255, 44 / 255, 50 / 255)
ICON_BOX_BG = (42 / 255, 42 / 255, 48 / 255)
DIVIDER_COL = (36 / 255, 36 / 255, 40 / 255)
TEXT_PRIMARY = (242 / 255, 244 / 255, 248 / 255)
TEXT_MUTED = (142 / 255, 144 / 255, 154 / 255)
ACCENT_BLUE = (56 / 255, 189 / 255, 248 / 255)
ACCENT_GREEN = (52 / 255, 211 / 255, 153 / 255)
ACCENT_RED = (248 / 255, 113 / 255, 113 / 255)

APP_CSS = """
window.zencool-window {
    background-color: #121214;
    color: #f2f4f8;
    border-radius: 14px;
}
.zc-close-btn {
    min-width: 26px;
    min-height: 26px;
    padding: 0;
    border-radius: 7px;
    background: transparent;
    color: #969aa6;
    border: none;
    box-shadow: none;
}
.zc-close-btn:hover {
    background-color: #2c2e36;
    color: #f2f4f8;
}
.zc-profile-btn {
    background-color: #142e26;
    color: #34d399;
    border: 1px solid #2e5648;
    border-radius: 7px;
    padding: 4px 10px;
    font-size: 12px;
    font-weight: 700;
    min-height: 28px;
}
.zc-profile-btn:hover {
    background-color: #1a3b31;
}
.zc-edit-btn {
    background-color: #262830;
    color: #f2f4f8;
    border: 1px solid #3a3e4a;
    border-radius: 7px;
    padding: 4px 10px;
    font-size: 12px;
    font-weight: 700;
    min-height: 28px;
}
.zc-edit-btn:hover {
    background-color: #323540;
}
.zc-sec-btn {
    background-color: #1c1e24;
    color: #cdd2dc;
    border: 1px solid #343640;
    border-radius: 7px;
    padding: 5px 12px;
    font-size: 12.5px;
    font-weight: 600;
    min-height: 30px;
}
.zc-sec-btn:hover {
    background-color: #262932;
}
.zc-new-btn {
    background-color: #1c1e24;
    color: #34d399;
    border: 1px solid #343640;
    border-radius: 7px;
    padding: 5px 12px;
    font-size: 12.5px;
    font-weight: 700;
    min-height: 30px;
}
.zc-new-btn:hover {
    background-color: #1f2e29;
}
.zc-del-btn {
    background-color: #1c1e24;
    color: #f87171;
    border: 1px solid #343640;
    border-radius: 7px;
    padding: 5px 12px;
    font-size: 12.5px;
    font-weight: 600;
    min-height: 30px;
}
.zc-del-btn:hover {
    background-color: #2e2024;
}
.zc-del-btn:disabled {
    opacity: 0.4;
}
.zc-save-btn {
    background-color: #10b981;
    color: #0c1210;
    border: none;
    border-radius: 7px;
    padding: 5px 16px;
    font-size: 12.5px;
    font-weight: 700;
    min-height: 30px;
}
.zc-save-btn:hover {
    background-color: #34d399;
}
.zc-dropdown button {
    background-color: #1c1e24;
    color: #f2f4f8;
    border: 1px solid #343640;
    border-radius: 7px;
    min-height: 30px;
}
.zc-hint {
    color: #828690;
    font-size: 11.5px;
}
.zc-footer {
    color: #8e909a;
    font-size: 12px;
}
.zc-footer-err {
    color: #f87171;
    font-size: 12px;
}
.zc-divider {
    background-color: #242428;
    min-height: 1px;
}
"""


def clamp01(v: float) -> float:
    return 0.0 if v < 0.0 else (1.0 if v > 1.0 else v)


def damp(current: float, target: float, lam: float, dt: float) -> float:
    factor = 1.0 - math.exp(-lam * dt)
    return current + (target - current) * factor


def lerp_rgb(
    a: Tuple[float, float, float],
    b: Tuple[float, float, float],
    t: float,
) -> Tuple[float, float, float]:
    t = clamp01(t)
    return (
        a[0] + (b[0] - a[0]) * t,
        a[1] + (b[1] - a[1]) * t,
        a[2] + (b[2] - a[2]) * t,
    )


def draw_rounded_rect(cr: cairo.Context, x: float, y: float, w: float, h: float, r: float) -> None:
    r = max(0.0, min(r, w / 2.0, h / 2.0))
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    cr.close_path()


def draw_mini_fan(
    cr: cairo.Context,
    cx: float,
    cy: float,
    radius: float,
    rgb: Tuple[float, float, float],
    angle_deg: float,
) -> None:
    cr.set_source_rgb(*rgb)
    for i in range(3):
        cr.save()
        cr.translate(cx, cy)
        cr.rotate(math.radians(angle_deg + i * 120.0))
        r = radius
        cr.move_to(0.0, -r * 0.15)
        cr.curve_to(r * 0.55, -r * 0.35, r * 0.80, -r * 0.90, r * 0.15, -r)
        cr.curve_to(-r * 0.20, -r, -r * 0.28, -r * 0.45, 0.0, -r * 0.15)
        cr.close_path()
        cr.fill()
        cr.restore()
    cr.arc(cx, cy, radius * 0.22, 0.0, math.tau)
    cr.fill()


# =============================================================================
# SegmentedModeBar (Auto | Manual | Curva) con píldora deslizante
# =============================================================================
class SegmentedModeBar(Gtk.DrawingArea):
    def __init__(self, on_mode_changed: Callable[[FanMode], None]) -> None:
        super().__init__()
        self._on_mode_changed = on_mode_changed
        self._mode = FanMode.AUTO
        self._pill_pos = 0.0
        self._pill_bg = (44 / 255, 46 / 255, 54 / 255)
        self._hover_idx = -1
        self._hover_alpha = [0.0, 0.0, 0.0]

        self.set_size_request(318, 36)
        self.set_hexpand(True)
        self.set_cursor_from_name("pointer")
        self.set_draw_func(self._on_draw)

        click = Gtk.GestureClick.new()
        click.set_button(1)
        click.connect("pressed", self._on_pressed)
        self.add_controller(click)

        motion = Gtk.EventControllerMotion.new()
        motion.connect("motion", self._on_motion)
        motion.connect("leave", self._on_leave)
        self.add_controller(motion)

    def set_mode_silently(self, mode: FanMode) -> None:
        self._mode = mode

    def _target_pill_bg(self) -> Tuple[float, float, float]:
        if self._mode == FanMode.MANUAL:
            return (24 / 255, 52 / 255, 70 / 255)
        if self._mode == FanMode.CURVE:
            return (20 / 255, 54 / 255, 44 / 255)
        return (44 / 255, 46 / 255, 54 / 255)

    def step_animation(self, dt: float) -> None:
        self._pill_pos = damp(self._pill_pos, float(self._mode), 18.0, dt)
        color_t = 1.0 - math.exp(-14.0 * dt)
        self._pill_bg = lerp_rgb(self._pill_bg, self._target_pill_bg(), color_t)
        for i in range(3):
            tgt = 1.0 if (i == self._hover_idx and i != int(self._mode)) else 0.0
            self._hover_alpha[i] = damp(self._hover_alpha[i], tgt, 16.0, dt)
        self.queue_draw()

    def _on_pressed(self, _gesture: Gtk.GestureClick, _n: int, x: float, _y: float) -> None:
        w = max(1, self.get_width())
        idx = max(0, min(2, int(x / (w / 3.0))))
        new_mode = FanMode(idx)
        if new_mode != self._mode:
            self._mode = new_mode
            self._on_mode_changed(new_mode)
            self.queue_draw()

    def _on_motion(self, _ctrl: Gtk.EventControllerMotion, x: float, _y: float) -> None:
        w = max(1, self.get_width())
        self._hover_idx = max(0, min(2, int(x / (w / 3.0))))

    def _on_leave(self, _ctrl: Gtk.EventControllerMotion) -> None:
        self._hover_idx = -1

    def _on_draw(self, _area: Gtk.DrawingArea, cr: cairo.Context, w: int, h: int) -> None:
        cr.set_antialias(cairo.ANTIALIAS_BEST)
        radius = 9.0

        draw_rounded_rect(cr, 0.5, 0.5, w - 1.0, h - 1.0, radius)
        cr.set_source_rgb(26 / 255, 26 / 255, 30 / 255)
        cr.fill_preserve()
        cr.set_source_rgb(42 / 255, 42 / 255, 48 / 255)
        cr.set_line_width(1.0)
        cr.stroke()

        pad = 3.0
        seg_w = (w - pad * 2.0) / 3.0

        for i in range(3):
            if self._hover_alpha[i] > 0.01:
                draw_rounded_rect(cr, pad + i * seg_w, pad, seg_w, h - pad * 2.0, radius - 2.0)
                cr.set_source_rgba(1.0, 1.0, 1.0, self._hover_alpha[i] * 0.10)
                cr.fill()

        sel_x = pad + self._pill_pos * seg_w
        draw_rounded_rect(cr, sel_x, pad, seg_w, h - pad * 2.0, radius - 2.0)
        cr.set_source_rgb(*self._pill_bg)
        cr.fill()

        labels = ("Auto", "Manual", "Curva")
        muted = (145 / 255, 148 / 255, 158 / 255)
        active_cols = ((1.0, 1.0, 1.0), ACCENT_BLUE, ACCENT_GREEN)

        cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        cr.set_font_size(12.0)
        for i, text in enumerate(labels):
            prox = clamp01(1.0 - abs(self._pill_pos - i))
            col = lerp_rgb(muted, active_cols[i], prox)
            if self._hover_alpha[i] > 0.01 and prox < 0.5:
                col = lerp_rgb(col, (210 / 255, 214 / 255, 224 / 255), self._hover_alpha[i] * 0.6)
            cr.set_source_rgb(*col)
            ext = cr.text_extents(text)
            tx = pad + i * seg_w + (seg_w - ext.width) / 2.0 - ext.x_bearing
            ty = (h - ext.height) / 2.0 - ext.y_bearing
            cr.move_to(tx, ty)
            cr.show_text(text)


# =============================================================================
# ModernSlider (0% - 100%) con gradiente y halo suave en Cairo
# =============================================================================
class ModernSlider(Gtk.DrawingArea):
    def __init__(self, on_value_changed: Callable[[int], None]) -> None:
        super().__init__()
        self._on_value_changed = on_value_changed
        self._value = 50
        self._display_value = 50.0
        self._accent_active = False
        self._accent_blend = 0.0
        self._is_hovered = False
        self._hover_blend = 0.0
        self._drag_blend = 0.0
        self.is_dragging = False
        self._drag_start_x = 0.0

        self.set_size_request(290, 30)
        self.set_hexpand(True)
        self.set_cursor_from_name("pointer")
        self.set_draw_func(self._on_draw)

        drag = Gtk.GestureDrag.new()
        drag.set_button(1)
        drag.connect("drag-begin", self._on_drag_begin)
        drag.connect("drag-update", self._on_drag_update)
        drag.connect("drag-end", self._on_drag_end)
        self.add_controller(drag)

        motion = Gtk.EventControllerMotion.new()
        motion.connect("enter", self._on_enter)
        motion.connect("leave", self._on_leave)
        self.add_controller(motion)

    @property
    def value(self) -> int:
        return self._value

    def set_value_silently(self, value: int) -> None:
        self._value = max(0, min(100, int(value)))

    def set_accent_active(self, active: bool) -> None:
        self._accent_active = active

    def step_animation(self, dt: float) -> None:
        tgt = float(self._value)
        if self.is_dragging:
            self._display_value = tgt
        else:
            self._display_value = damp(self._display_value, tgt, 18.0, dt)
        self._accent_blend = damp(self._accent_blend, 1.0 if self._accent_active else 0.0, 14.0, dt)
        self._hover_blend = damp(self._hover_blend, 1.0 if self._is_hovered else 0.0, 18.0, dt)
        self._drag_blend = damp(self._drag_blend, 1.0 if self.is_dragging else 0.0, 20.0, dt)
        self.queue_draw()

    def _update_from_x(self, mx: float) -> None:
        pad = 10.0
        usable = max(1.0, self.get_width() - pad * 2.0)
        ratio = clamp01((mx - pad) / usable)
        new_val = int(round(ratio * 100.0))
        if new_val != self._value or not self._accent_active:
            self._value = new_val
            self._display_value = float(new_val)
            self._on_value_changed(new_val)
            self.queue_draw()

    def _on_drag_begin(self, _g: Gtk.GestureDrag, x: float, _y: float) -> None:
        self.is_dragging = True
        self._drag_start_x = x
        self._update_from_x(x)

    def _on_drag_update(self, _g: Gtk.GestureDrag, dx: float, _dy: float) -> None:
        if self.is_dragging:
            self._update_from_x(self._drag_start_x + dx)

    def _on_drag_end(self, _g: Gtk.GestureDrag, _dx: float, _dy: float) -> None:
        self.is_dragging = False

    def _on_enter(self, _c: Gtk.EventControllerMotion, _x: float, _y: float) -> None:
        self._is_hovered = True

    def _on_leave(self, _c: Gtk.EventControllerMotion) -> None:
        self._is_hovered = False

    def _on_draw(self, _area: Gtk.DrawingArea, cr: cairo.Context, w: int, h: int) -> None:
        cr.set_antialias(cairo.ANTIALIAS_BEST)
        pad = 10.0
        track_h = 6.0
        track_y = (h - track_h) / 2.0
        track_w = max(1.0, w - pad * 2.0)

        draw_rounded_rect(cr, pad, track_y, track_w, track_h, track_h / 2.0)
        cr.set_source_rgb(46 / 255, 48 / 255, 56 / 255)
        cr.fill()

        fill_w = track_w * (self._display_value / 100.0)
        if fill_w > 0.5:
            actual_w = max(track_h, fill_w)
            start_col = lerp_rgb((95 / 255, 100 / 255, 112 / 255), (14 / 255, 165 / 255, 233 / 255), self._accent_blend)
            end_col = lerp_rgb((105 / 255, 110 / 255, 122 / 255), ACCENT_BLUE, self._accent_blend)
            pat = cairo.LinearGradient(pad, 0, pad + actual_w, 0)
            pat.add_color_stop_rgb(0.0, *start_col)
            pat.add_color_stop_rgb(1.0, *end_col)
            draw_rounded_rect(cr, pad, track_y, actual_w, track_h, track_h / 2.0)
            cr.set_source(pat)
            cr.fill()

        thumb_cx = pad + fill_w
        thumb_cy = h / 2.0
        emphasis = max(self._hover_blend * 0.65, self._drag_blend)
        ring_col = lerp_rgb((110 / 255, 115 / 255, 128 / 255), ACCENT_BLUE, self._accent_blend)

        if emphasis > 0.01:
            glow_r = 8.5 + emphasis * 3.8
            glow_a = emphasis * (55.0 + self._accent_blend * 35.0) / 255.0
            cr.set_source_rgba(ring_col[0], ring_col[1], ring_col[2], glow_a)
            cr.arc(thumb_cx, thumb_cy, glow_r, 0.0, math.tau)
            cr.fill()

        thumb_r = (13.5 + self._hover_blend * 1.4 + self._drag_blend * 1.4) / 2.0
        cr.set_source_rgb(1.0, 1.0, 1.0)
        cr.arc(thumb_cx, thumb_cy, thumb_r, 0.0, math.tau)
        cr.fill_preserve()
        cr.set_source_rgb(*ring_col)
        cr.set_line_width(1.8 + self._drag_blend * 0.4)
        cr.stroke()


# =============================================================================
# MiniCurvePreview (gráfico compacto dentro de la tarjeta)
# =============================================================================
class MiniCurvePreview(Gtk.DrawingArea):
    def __init__(self, on_click: Callable[[], None]) -> None:
        super().__init__()
        self._on_click = on_click
        self._curve: List[CurvePoint] = default_curve()
        self._cpu_temp = 50
        self._display_temp = 50.0
        self._pulse_phase = 0.0
        self._is_hovered = False
        self._hover_blend = 0.0

        self.set_size_request(132, 38)
        self.set_cursor_from_name("pointer")
        self.set_draw_func(self._on_draw)

        click = Gtk.GestureClick.new()
        click.set_button(1)
        click.connect("pressed", lambda *_a: self._on_click())
        self.add_controller(click)

        motion = Gtk.EventControllerMotion.new()
        motion.connect("enter", lambda *_a: setattr(self, "_is_hovered", True))
        motion.connect("leave", lambda *_a: setattr(self, "_is_hovered", False))
        self.add_controller(motion)

    def set_data(self, curve: List[CurvePoint], cpu_temp: int) -> None:
        self._curve = curve if curve else default_curve()
        self._cpu_temp = cpu_temp
        if self._display_temp <= 0.0:
            self._display_temp = float(cpu_temp)

    def step_animation(self, dt: float, pulse_phase: float) -> None:
        self._pulse_phase = pulse_phase
        self._display_temp = damp(self._display_temp, float(self._cpu_temp), 8.0, dt)
        self._hover_blend = damp(self._hover_blend, 1.0 if self._is_hovered else 0.0, 14.0, dt)
        self.queue_draw()

    def _on_draw(self, _area: Gtk.DrawingArea, cr: cairo.Context, w: int, h: int) -> None:
        cr.set_antialias(cairo.ANTIALIAS_BEST)
        border_col = lerp_rgb((44 / 255, 46 / 255, 54 / 255), (52 / 255, 140 / 255, 108 / 255), self._hover_blend)
        draw_rounded_rect(cr, 0.5, 0.5, w - 1.0, h - 1.0, 6.0)
        cr.set_source_rgb(22 / 255, 22 / 255, 26 / 255)
        cr.fill_preserve()
        cr.set_source_rgb(*border_col)
        cr.set_line_width(1.0)
        cr.stroke()

        if len(self._curve) < 2:
            return

        pad = 5.0
        gw = max(1.0, w - pad * 2.0)
        gh = max(1.0, h - pad * 2.0)

        pts = [(pad, pad + gh - (self._curve[0].percent / 100.0) * gh)]
        for p in self._curve:
            px = pad + ((p.temp - 30.0) / 70.0) * gw
            py = pad + gh - (p.percent / 100.0) * gh
            pts.append((px, py))
        pts.append((pad + gw, pad + gh - (self._curve[-1].percent / 100.0) * gh))

        # Área degradada verde
        pat = cairo.LinearGradient(0, pad, 0, pad + gh)
        pat.add_color_stop_rgba(0.0, *ACCENT_GREEN, 0.28)
        pat.add_color_stop_rgba(1.0, *ACCENT_GREEN, 0.02)
        cr.move_to(pts[0][0], pts[0][1])
        for px, py in pts[1:]:
            cr.line_to(px, py)
        cr.line_to(pad + gw, pad + gh)
        cr.line_to(pad, pad + gh)
        cr.close_path()
        cr.set_source(pat)
        cr.fill()

        # Línea
        cr.move_to(pts[0][0], pts[0][1])
        for px, py in pts[1:]:
            cr.line_to(px, py)
        cr.set_source_rgb(*ACCENT_GREEN)
        cr.set_line_width(1.8)
        cr.stroke()

        # Punto pulsante en temperatura actual
        clamped_t = max(30.0, min(100.0, self._display_temp))
        pct = evaluate_curve(self._curve, self._display_temp)
        dx = pad + ((clamped_t - 30.0) / 70.0) * gw
        dy = pad + gh - (pct / 100.0) * gh

        pulse = 0.5 + 0.5 * math.sin(self._pulse_phase)
        halo_r = 3.5 + pulse * 3.2
        halo_a = (120.0 * (1.0 - pulse * 0.7)) / 255.0
        cr.set_source_rgba(*ACCENT_GREEN, halo_a)
        cr.arc(dx, dy, halo_r, 0.0, math.tau)
        cr.fill()

        cr.set_source_rgb(1.0, 1.0, 1.0)
        cr.arc(dx, dy, 2.8, 0.0, math.tau)
        cr.fill()


# =============================================================================
# Canvas interactivo del Editor de Curvas
# =============================================================================
class CurveGraphCanvas(Gtk.DrawingArea):
    def __init__(
        self,
        get_points: Callable[[], List[CurvePoint]],
        on_changed: Callable[[], None],
    ) -> None:
        super().__init__()
        self._get_points = get_points
        self._on_changed = on_changed
        self._cpu_temp = 50
        self._display_temp = 50.0
        self._pulse_phase = 0.0
        self._drag_idx = -1
        self._hover_idx = -1
        self._drag_start = (0.0, 0.0)
        self._node_focus = [0.0] * 16

        self.set_size_request(496, 268)
        self.set_hexpand(True)
        self.set_vexpand(True)
        self.set_draw_func(self._on_draw)

        # Arrastre con clic izquierdo
        drag = Gtk.GestureDrag.new()
        drag.set_button(1)
        drag.connect("drag-begin", self._on_drag_begin)
        drag.connect("drag-update", self._on_drag_update)
        drag.connect("drag-end", self._on_drag_end)
        self.add_controller(drag)

        # Doble clic izquierdo para agregar nodo
        dbl = Gtk.GestureClick.new()
        dbl.set_button(1)
        dbl.connect("pressed", self._on_left_press)
        self.add_controller(dbl)

        # Clic derecho para eliminar nodo
        rclick = Gtk.GestureClick.new()
        rclick.set_button(3)
        rclick.connect("pressed", self._on_right_press)
        self.add_controller(rclick)

        # Hover
        motion = Gtk.EventControllerMotion.new()
        motion.connect("motion", self._on_motion)
        motion.connect("leave", self._on_leave)
        self.add_controller(motion)

    def set_cpu_temp(self, temp: int) -> None:
        self._cpu_temp = temp

    def reset_interaction(self) -> None:
        self._drag_idx = -1
        self._hover_idx = -1

    def step_animation(self, dt: float) -> None:
        self._display_temp = damp(self._display_temp, float(self._cpu_temp), 8.0, dt)
        self._pulse_phase = (self._pulse_phase + dt * 3.2) % math.tau
        pts = self._get_points()
        for i in range(min(len(self._node_focus), len(pts))):
            tgt = 1.0 if (i == self._drag_idx or i == self._hover_idx) else 0.0
            self._node_focus[i] = damp(self._node_focus[i], tgt, 18.0, dt)
        self.queue_draw()

    def _graph_rect(self) -> Tuple[float, float, float, float]:
        w = max(120.0, float(self.get_width()))
        h = max(120.0, float(self.get_height()))
        left = 44.0
        top = 12.0
        right = w - 16.0
        bottom = h - 26.0
        return (left, top, max(40.0, right - left), max(40.0, bottom - top))

    def _to_screen(self, pt: CurvePoint, gr: Tuple[float, float, float, float]) -> Tuple[float, float]:
        gx, gy, gw, gh = gr
        x = gx + ((pt.temp - 30.0) / 70.0) * gw
        y = (gy + gh) - (pt.percent / 100.0) * gh
        return x, y

    def _from_screen(self, mx: float, my: float, gr: Tuple[float, float, float, float]) -> CurvePoint:
        gx, gy, gw, gh = gr
        rx = (mx - gx) / max(1.0, gw)
        ry = ((gy + gh) - my) / max(1.0, gh)
        temp = int(round(30.0 + rx * 70.0))
        pct = int(round(ry * 100.0))
        return CurvePoint(temp, pct)

    def _hit_test(self, mx: float, my: float) -> int:
        gr = self._graph_rect()
        pts = self._get_points()
        hit_r2 = 12.0 * 12.0
        for i, p in enumerate(pts):
            sx, sy = self._to_screen(p, gr)
            dx = mx - sx
            dy = my - sy
            if dx * dx + dy * dy <= hit_r2:
                return i
        return -1

    def _on_drag_begin(self, _g: Gtk.GestureDrag, x: float, y: float) -> None:
        self._drag_start = (x, y)
        hit = self._hit_test(x, y)
        if hit >= 0:
            self._drag_idx = hit

    def _on_drag_update(self, _g: Gtk.GestureDrag, dx: float, dy: float) -> None:
        pts = self._get_points()
        if 0 <= self._drag_idx < len(pts):
            gr = self._graph_rect()
            pts[self._drag_idx] = self._from_screen(self._drag_start[0] + dx, self._drag_start[1] + dy, gr)
            self._on_changed()
            self.queue_draw()

    def _on_drag_end(self, _g: Gtk.GestureDrag, _dx: float, _dy: float) -> None:
        if self._drag_idx >= 0:
            self._drag_idx = -1
            self._get_points().sort()
            self._on_changed()
            self.queue_draw()

    def _on_left_press(self, _g: Gtk.GestureClick, n_press: int, x: float, y: float) -> None:
        if n_press != 2:
            return
        gr = self._graph_rect()
        gx, gy, gw, gh = gr
        pts = self._get_points()
        if gx <= x <= gx + gw and gy <= y <= gy + gh and len(pts) < 10:
            if self._hit_test(x, y) < 0:
                pts.append(self._from_screen(x, y, gr))
                pts.sort()
                self._on_changed()
                self.queue_draw()

    def _on_right_press(self, _g: Gtk.GestureClick, _n: int, x: float, y: float) -> None:
        pts = self._get_points()
        hit = self._hit_test(x, y)
        if hit >= 0 and len(pts) > 2:
            pts.pop(hit)
            self._hover_idx = -1
            self._drag_idx = -1
            self._on_changed()
            self.queue_draw()

    def _on_motion(self, _c: Gtk.EventControllerMotion, x: float, y: float) -> None:
        if self._drag_idx >= 0:
            return
        hit = self._hit_test(x, y)
        if hit != self._hover_idx:
            self._hover_idx = hit
            self.set_cursor_from_name("grab" if hit >= 0 else "default")

    def _on_leave(self, _c: Gtk.EventControllerMotion) -> None:
        if self._drag_idx < 0:
            self._hover_idx = -1
            self.set_cursor_from_name("default")

    def _on_draw(self, _area: Gtk.DrawingArea, cr: cairo.Context, _w: int, _h: int) -> None:
        cr.set_antialias(cairo.ANTIALIAS_BEST)
        gx, gy, gw, gh = self._graph_rect()
        gr = (gx, gy, gw, gh)

        # Fondo del gráfico
        draw_rounded_rect(cr, gx, gy, gw, gh, 8.0)
        cr.set_source_rgb(26 / 255, 26 / 255, 30 / 255)
        cr.fill_preserve()
        cr.set_source_rgb(44 / 255, 46 / 255, 54 / 255)
        cr.set_line_width(1.0)
        cr.stroke()

        # Grilla + etiquetas de ejes
        cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
        cr.set_font_size(10.5)
        for pct in range(0, 101, 25):
            y = (gy + gh) - (pct / 100.0) * gh
            if 0 < pct < 100:
                cr.set_source_rgb(36 / 255, 38 / 255, 44 / 255)
                cr.set_line_width(1.0)
                cr.move_to(gx + 1, y)
                cr.line_to(gx + gw - 1, y)
                cr.stroke()
            lbl = f"{pct}%"
            ext = cr.text_extents(lbl)
            cr.set_source_rgb(130 / 255, 134 / 255, 144 / 255)
            cr.move_to(gx - 8 - ext.width - ext.x_bearing, y + ext.height / 2.0)
            cr.show_text(lbl)

        for temp in range(30, 101, 10):
            x = gx + ((temp - 30.0) / 70.0) * gw
            if 30 < temp < 100:
                cr.set_source_rgb(36 / 255, 38 / 255, 44 / 255)
                cr.set_line_width(1.0)
                cr.move_to(x, gy + 1)
                cr.line_to(x, gy + gh - 1)
                cr.stroke()
            lbl = f"{temp}°"
            ext = cr.text_extents(lbl)
            cr.set_source_rgb(130 / 255, 134 / 255, 144 / 255)
            cr.move_to(x - ext.width / 2.0 - ext.x_bearing, gy + gh + 16)
            cr.show_text(lbl)

        pts = self._get_points()
        ordered = sorted(pts)

        # Curva + relleno degradado
        if len(ordered) >= 2:
            line_pts = [(gx, (gy + gh) - (ordered[0].percent / 100.0) * gh)]
            for p in ordered:
                line_pts.append(self._to_screen(p, gr))
            line_pts.append((gx + gw, (gy + gh) - (ordered[-1].percent / 100.0) * gh))

            pat = cairo.LinearGradient(0, gy, 0, gy + gh)
            pat.add_color_stop_rgba(0.0, *ACCENT_GREEN, 0.25)
            pat.add_color_stop_rgba(1.0, *ACCENT_GREEN, 0.02)

            cr.move_to(*line_pts[0])
            for lp in line_pts[1:]:
                cr.line_to(*lp)
            cr.line_to(gx + gw, gy + gh)
            cr.line_to(gx, gy + gh)
            cr.close_path()
            cr.set_source(pat)
            cr.fill()

            cr.move_to(*line_pts[0])
            for lp in line_pts[1:]:
                cr.line_to(*lp)
            cr.set_source_rgb(*ACCENT_GREEN)
            cr.set_line_width(2.2)
            cr.stroke()

        # Línea vertical punteada + punto azul pulsante para temperatura actual
        clamped_t = max(30.0, min(100.0, self._display_temp))
        live_pct = evaluate_curve(ordered, self._display_temp)
        tx = gx + ((clamped_t - 30.0) / 70.0) * gw
        ty = (gy + gh) - (live_pct / 100.0) * gh

        cr.save()
        cr.set_source_rgba(1.0, 1.0, 1.0, 0.35)
        cr.set_line_width(1.0)
        cr.set_dash([4.0, 4.0])
        cr.move_to(tx, gy + 1)
        cr.line_to(tx, gy + gh - 1)
        cr.stroke()
        cr.restore()

        pulse = 0.5 + 0.5 * math.sin(self._pulse_phase)
        pulse_r = 5.5 + pulse * 6.5
        pulse_a = (135.0 * (1.0 - pulse * 0.78)) / 255.0
        cr.set_source_rgba(*ACCENT_BLUE, pulse_a)
        cr.arc(tx, ty, pulse_r, 0.0, math.tau)
        cr.fill()

        cr.set_source_rgb(*ACCENT_BLUE)
        cr.arc(tx, ty, 4.5, 0.0, math.tau)
        cr.fill()

        # Nodos editables
        for i, p in enumerate(pts):
            sx, sy = self._to_screen(p, gr)
            active = (i == self._drag_idx or i == self._hover_idx)
            focus = self._node_focus[i] if i < len(self._node_focus) else (1.0 if active else 0.0)
            r = 5.5 + focus * 1.8

            if focus > 0.02:
                glow_r = r + 3.5 * focus
                cr.set_source_rgba(*ACCENT_GREEN, focus * 0.33)
                cr.arc(sx, sy, glow_r, 0.0, math.tau)
                cr.fill()

            cr.set_source_rgb(1.0, 1.0, 1.0)
            cr.arc(sx, sy, r, 0.0, math.tau)
            cr.fill_preserve()
            cr.set_source_rgb(*ACCENT_GREEN)
            cr.set_line_width(2.0 + focus * 0.5)
            cr.stroke()

            if active:
                lbl = f"{p.temp}°C • {p.percent}%"
                cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
                cr.set_font_size(11.0)
                ext = cr.text_extents(lbl)
                bw = ext.width + 12.0
                bh = ext.height + 8.0
                lx = max(gx + 2.0, min(gx + gw - bw - 2.0, sx - bw / 2.0))
                ly = sy - bh - 12.0
                if ly < gy + 2.0:
                    ly = sy + 12.0
                draw_rounded_rect(cr, lx, ly, bw, bh, 5.0)
                cr.set_source_rgba(18 / 255, 18 / 255, 22 / 255, 0.92)
                cr.fill_preserve()
                cr.set_source_rgba(*ACCENT_GREEN, 0.45)
                cr.set_line_width(1.0)
                cr.stroke()
                cr.set_source_rgb(1.0, 1.0, 1.0)
                cr.move_to(lx + 6.0 - ext.x_bearing, ly + 4.0 - ext.y_bearing)
                cr.show_text(lbl)


# =============================================================================
# Ventana Editor de Perfiles de Curva
# =============================================================================
class CurveEditorWindow(Adw.Window):
    def __init__(
        self,
        parent: Gtk.Window,
        profiles: List[CurveProfile],
        active_idx: int,
        cpu_temp: int,
        on_save: Callable[[List[CurveProfile], int], None],
    ) -> None:
        super().__init__(transient_for=parent)
        self.add_css_class("zencool-window")
        self.set_title("Perfiles de Curva — ZenCool")
        self.set_default_size(540, 452)
        self.set_resizable(False)

        self._profiles = [p.clone() for p in profiles] if profiles else default_profiles(None)
        self._selected_idx = max(0, min(len(self._profiles) - 1, active_idx))
        self._cpu_temp = cpu_temp
        self._on_save = on_save
        self._updating_dropdown = False
        self._last_tick = time.monotonic()

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.set_content(root)

        # Cabecera arrastrable estilo ZenCool
        handle = Gtk.WindowHandle()
        hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        hdr.set_margin_start(18)
        hdr.set_margin_end(12)
        hdr.set_margin_top(12)
        hdr.set_margin_bottom(8)
        handle.set_child(hdr)

        title_lbl = Gtk.Label()
        title_lbl.set_markup('<b><span size="12000" foreground="#f2f4f8">Perfiles de Curva</span><span size="12000" foreground="#34d399">.</span></b>')
        title_lbl.set_halign(Gtk.Align.START)
        hdr.append(title_lbl)

        spacer = Gtk.Box()
        spacer.set_hexpand(True)
        hdr.append(spacer)

        self._badge_lbl = Gtk.Label()
        self._badge_lbl.set_valign(Gtk.Align.CENTER)
        hdr.append(self._badge_lbl)

        btn_close = Gtk.Button(label="✕")
        btn_close.add_css_class("zc-close-btn")
        btn_close.connect("clicked", lambda _b: self.close())
        hdr.append(btn_close)
        root.append(handle)

        # Barra de selector de perfiles
        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        bar.set_margin_start(18)
        bar.set_margin_end(18)
        bar.set_margin_bottom(6)

        self._str_list = Gtk.StringList()
        self._dropdown = Gtk.DropDown(model=self._str_list)
        self._dropdown.add_css_class("zc-dropdown")
        self._dropdown.set_hexpand(True)
        self._dropdown.connect("notify::selected", self._on_profile_selected)
        bar.append(self._dropdown)

        btn_new = Gtk.Button(label="+ Nueva")
        btn_new.add_css_class("zc-new-btn")
        btn_new.connect("clicked", self._on_new_profile)
        bar.append(btn_new)

        self._btn_delete = Gtk.Button(label="Eliminar")
        self._btn_delete.add_css_class("zc-del-btn")
        self._btn_delete.connect("clicked", self._on_delete_profile)
        bar.append(self._btn_delete)
        root.append(bar)

        # Canvas interactivo
        self._canvas = CurveGraphCanvas(self._current_points, self._update_badge)
        self._canvas.set_cpu_temp(cpu_temp)
        self._canvas.set_margin_start(8)
        self._canvas.set_margin_end(8)
        root.append(self._canvas)

        # Divisor + Footer
        div = Gtk.Box()
        div.add_css_class("zc-divider")
        div.set_margin_top(6)
        root.append(div)

        foot = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        foot.set_margin_start(18)
        foot.set_margin_end(18)
        foot.set_margin_top(12)
        foot.set_margin_bottom(14)

        hint = Gtk.Label(label="Arrastrá • Doble clic: + • Clic der.: −")
        hint.add_css_class("zc-hint")
        hint.set_hexpand(True)
        hint.set_halign(Gtk.Align.START)
        foot.append(hint)

        btn_reset = Gtk.Button(label="Restablecer")
        btn_reset.add_css_class("zc-sec-btn")
        btn_reset.connect("clicked", self._on_reset)
        foot.append(btn_reset)

        btn_save = Gtk.Button(label="Guardar")
        btn_save.add_css_class("zc-save-btn")
        btn_save.connect("clicked", self._on_save_clicked)
        foot.append(btn_save)
        root.append(foot)

        self._refresh_dropdown()
        self._update_badge()
        self._tick_id = GLib.timeout_add(16, self._on_tick)
        self.connect("close-request", self._on_close_request)

    def _current_points(self) -> List[CurvePoint]:
        return self._profiles[self._selected_idx].points

    def _refresh_dropdown(self) -> None:
        self._updating_dropdown = True
        while self._str_list.get_n_items() > 0:
            self._str_list.remove(0)
        for prof in self._profiles:
            self._str_list.append(prof.name)
        self._dropdown.set_selected(self._selected_idx)
        self._btn_delete.set_sensitive(len(self._profiles) > 1)
        self._updating_dropdown = False

    def _update_badge(self) -> None:
        ordered = sorted(self._current_points())
        pct = evaluate_curve(ordered, self._cpu_temp)
        self._badge_lbl.set_markup(
            f'<b><span size="9500" foreground="#34d399">CPU: {self._cpu_temp} °C  →  {pct}%</span></b>'
        )

    def update_live_temp(self, temp: int) -> None:
        self._cpu_temp = temp
        self._canvas.set_cpu_temp(temp)
        self._update_badge()

    def update_live(self, temp: int, profiles: List[CurveProfile], active_idx: int) -> None:
        self._cpu_temp = temp
        self._profiles = [p.clone() for p in profiles] if profiles else default_profiles(None)
        self._selected_idx = max(0, min(len(self._profiles) - 1, active_idx))
        self._canvas.set_cpu_temp(temp)
        self._refresh_dropdown()
        self._update_badge()
        self._canvas.queue_draw()

    def _on_profile_selected(self, _dd: Gtk.DropDown, _pspec: object) -> None:
        if self._updating_dropdown:
            return
        idx = self._dropdown.get_selected()
        if 0 <= idx < len(self._profiles):
            self._selected_idx = idx
            self._canvas.reset_interaction()
            self._update_badge()
            self._canvas.queue_draw()

    def _on_new_profile(self, _btn: Gtk.Button) -> None:
        dlg = Adw.Window(transient_for=self, modal=True)
        dlg.add_css_class("zencool-window")
        dlg.set_title("Nuevo perfil")
        dlg.set_default_size(320, 140)
        dlg.set_resizable(False)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.set_margin_start(18)
        box.set_margin_end(18)
        box.set_margin_top(16)
        box.set_margin_bottom(16)
        dlg.set_content(box)

        lbl = Gtk.Label(label="Nombre del nuevo perfil:")
        lbl.set_halign(Gtk.Align.START)
        box.append(lbl)

        entry = Gtk.Entry()
        entry.set_text(f"Curva {len(self._profiles) + 1}")
        box.append(entry)

        btns = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        btns.set_halign(Gtk.Align.END)

        b_cancel = Gtk.Button(label="Cancelar")
        b_cancel.add_css_class("zc-sec-btn")
        b_cancel.connect("clicked", lambda _b: dlg.close())
        btns.append(b_cancel)

        def create_it(*_a: object) -> None:
            name = CurveProfile.sanitize_name(entry.get_text())
            copy_pts = [CurvePoint(p.temp, p.percent) for p in self._current_points()]
            self._profiles.append(CurveProfile(name, copy_pts))
            self._selected_idx = len(self._profiles) - 1
            self._refresh_dropdown()
            self._update_badge()
            self._canvas.queue_draw()
            dlg.close()

        b_ok = Gtk.Button(label="Crear")
        b_ok.add_css_class("zc-save-btn")
        b_ok.connect("clicked", create_it)
        entry.connect("activate", create_it)
        btns.append(b_ok)
        box.append(btns)

        dlg.present()
        entry.grab_focus()

    def _on_delete_profile(self, _btn: Gtk.Button) -> None:
        if len(self._profiles) <= 1:
            return
        self._profiles.pop(self._selected_idx)
        self._selected_idx = max(0, self._selected_idx - 1)
        self._canvas.reset_interaction()
        self._refresh_dropdown()
        self._update_badge()
        self._canvas.queue_draw()

    def _on_reset(self, _btn: Gtk.Button) -> None:
        prof = self._profiles[self._selected_idx]
        if "75" in prof.name:
            prof.points = max75_curve()
        else:
            prof.points = default_curve()
        self._update_badge()
        self._canvas.queue_draw()

    def _on_save_clicked(self, _btn: Gtk.Button) -> None:
        for p in self._profiles:
            p.points.sort()
        self._on_save(self._profiles, self._selected_idx)
        self.close()

    def _on_tick(self) -> bool:
        now = time.monotonic()
        dt = max(0.004, min(0.05, now - self._last_tick))
        self._last_tick = now
        if self.get_visible():
            self._canvas.step_animation(dt)
        return True

    def _on_close_request(self, _win: Gtk.Window) -> bool:
        if self._tick_id:
            GLib.source_remove(self._tick_id)
            self._tick_id = 0
        return False


# =============================================================================
# Ventana principal de control (Popup moderno oscuro matte)
# =============================================================================
class ZenCoolWindow(Adw.ApplicationWindow):
    def __init__(
        self,
        app: "ZenCoolApplication",
        on_state_changed: Callable[[FanMode, int, str, bool, int], None],
    ) -> None:
        super().__init__(application=app)
        self._app = app
        self._on_state_changed = on_state_changed

        self.add_css_class("zencool-window")
        self.set_title("ZenCool")
        self.set_default_size(362, 286)
        self.set_resizable(False)

        # Estado
        self._mode = FanMode.AUTO
        self._manual_percent = 50
        self._applied_percent = 0
        self._pending_manual = -1
        self._service_connected = False
        self._cpu_temp = 0
        self._fan_rpm = 0
        self._active_profile_idx = 0
        self._profiles: List[CurveProfile] = default_profiles(None)
        self._editor: Optional[CurveEditorWindow] = None

        # Animación
        self._last_tick = time.monotonic()
        self._fan_angle = 0.0
        self._fan_angular_speed = 0.0
        self._pulse_phase = 0.0
        self._display_percent = 50.0
        self._cur_accent = ACCENT_BLUE
        self._cur_fan_col = (195 / 255, 200 / 255, 210 / 255)
        self._cur_pill_bg = (34 / 255, 35 / 255, 40 / 255)
        self._cur_pill_text = TEXT_MUTED

        self._debounce_id = 0

        # Layout raíz
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.set_content(root)

        # 1) Cabecera arrastrable (ZenCool. + Pill de estado + botón cerrar)
        handle = Gtk.WindowHandle()
        header_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        header_box.set_margin_start(16)
        header_box.set_margin_end(12)
        header_box.set_margin_top(10)
        header_box.set_margin_bottom(6)
        handle.set_child(header_box)

        self._header_canvas = Gtk.DrawingArea()
        self._header_canvas.set_size_request(294, 30)
        self._header_canvas.set_hexpand(True)
        self._header_canvas.set_draw_func(self._draw_header)
        header_box.append(self._header_canvas)

        btn_close = Gtk.Button(label="✕")
        btn_close.add_css_class("zc-close-btn")
        btn_close.set_valign(Gtk.Align.CENTER)
        btn_close.set_tooltip_text("Ocultar en la barra superior")
        btn_close.connect("clicked", lambda _b: self.hide())
        header_box.append(btn_close)
        root.append(handle)

        # 2) Barra segmentada (Auto | Manual | Curva)
        self._mode_bar = SegmentedModeBar(self.set_mode)
        self._mode_bar.set_margin_start(16)
        self._mode_bar.set_margin_end(16)
        self._mode_bar.set_margin_top(4)
        self._mode_bar.set_margin_bottom(10)
        root.append(self._mode_bar)

        # 3) Tarjeta principal (Overlay con fondo/telemetría en Cairo + controles interactivos abajo)
        card_overlay = Gtk.Overlay()
        card_overlay.set_margin_start(16)
        card_overlay.set_margin_end(16)
        card_overlay.set_size_request(330, 128)

        self._card_bg = Gtk.DrawingArea()
        self._card_bg.set_size_request(330, 128)
        self._card_bg.set_draw_func(self._draw_card)
        card_overlay.set_child(self._card_bg)

        controls_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        controls_box.set_valign(Gtk.Align.END)
        controls_box.set_margin_start(14)
        controls_box.set_margin_end(14)
        controls_box.set_margin_bottom(14)

        self._slider = ModernSlider(self._on_slider_changed)
        controls_box.append(self._slider)

        self._curve_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self._curve_row.set_visible(False)

        self._mini_curve = MiniCurvePreview(self.open_curve_editor)
        self._curve_row.append(self._mini_curve)

        self._btn_switch_profile = Gtk.Button(label="Mi Curva ↻")
        self._btn_switch_profile.add_css_class("zc-profile-btn")
        self._btn_switch_profile.set_valign(Gtk.Align.CENTER)
        self._btn_switch_profile.set_hexpand(True)
        self._btn_switch_profile.connect("clicked", self._on_switch_profile)
        self._curve_row.append(self._btn_switch_profile)

        self._btn_edit = Gtk.Button(label="Editar")
        self._btn_edit.add_css_class("zc-edit-btn")
        self._btn_edit.set_valign(Gtk.Align.CENTER)
        self._btn_edit.connect("clicked", lambda _b: self.open_curve_editor())
        self._curve_row.append(self._btn_edit)

        controls_box.append(self._curve_row)
        card_overlay.add_overlay(controls_box)
        root.append(card_overlay)

        # 4) Divisor + Pie de página
        div = Gtk.Box()
        div.add_css_class("zc-divider")
        div.set_margin_top(14)
        root.append(div)

        foot = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        foot.set_margin_start(18)
        foot.set_margin_end(18)
        foot.set_margin_top(12)
        foot.set_margin_bottom(14)

        self._footer_lbl = Gtk.Label(label="Conectando al servicio...")
        self._footer_lbl.add_css_class("zc-footer")
        self._footer_lbl.set_halign(Gtk.Align.START)
        self._footer_lbl.set_hexpand(True)
        foot.append(self._footer_lbl)
        root.append(foot)

        # Atajos de teclado (Escape oculta, Ctrl+Q sale)
        key_ctrl = Gtk.EventControllerKey.new()
        key_ctrl.connect("key-pressed", self._on_key_pressed)
        self.add_controller(key_ctrl)

        self.connect("close-request", self._on_close_request)

        # Timers: animación 60fps cuando visible + sondeo de estado cada 1.5s
        self._anim_id = GLib.timeout_add(16, self._on_anim_tick)
        self._poll_id = GLib.timeout_add(1500, self._on_poll_tick)
        self.refresh_status()

    def _active_profile(self) -> CurveProfile:
        if not self._profiles:
            self._profiles = default_profiles(None)
        if self._active_profile_idx < 0 or self._active_profile_idx >= len(self._profiles):
            self._active_profile_idx = 0
        return self._profiles[self._active_profile_idx]

    def _on_key_pressed(self, _c: Gtk.EventControllerKey, keyval: int, _code: int, state: Gdk.ModifierType) -> bool:
        if keyval == Gdk.KEY_Escape:
            self.hide()
            return True
        if keyval in (Gdk.KEY_q, Gdk.KEY_Q) and (state & Gdk.ModifierType.CONTROL_MASK):
            self._app.quit_completely()
            return True
        return False

    def _on_close_request(self, _win: Gtk.Window) -> bool:
        # Si el ícono en bandeja está activo, ocultar en segundo plano en vez de cerrar la app
        if self._app.tray_active():
            self.hide()
            return True
        return False

    def cleanup(self) -> None:
        if self._anim_id:
            GLib.source_remove(self._anim_id)
            self._anim_id = 0
        if self._poll_id:
            GLib.source_remove(self._poll_id)
            self._poll_id = 0
        if self._debounce_id:
            GLib.source_remove(self._debounce_id)
            self._debounce_id = 0

    def _draw_header(self, _area: Gtk.DrawingArea, cr: cairo.Context, w: int, h: int) -> None:
        cr.set_antialias(cairo.ANTIALIAS_BEST)
        cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        cr.set_font_size(16.0)

        brand = "ZenCool"
        ext = cr.text_extents(brand)
        by = (h + ext.height) / 2.0 - 1.0
        cr.set_source_rgb(*TEXT_PRIMARY)
        cr.move_to(2.0, by)
        cr.show_text(brand)

        cr.set_source_rgb(*self._cur_accent)
        cr.move_to(2.0 + ext.x_advance + 0.5, by)
        cr.show_text(".")

        # Pill de estado a la derecha
        pill_text = (
            "OFFLINE"
            if not self._service_connected
            else ("MANUAL" if self._mode == FanMode.MANUAL else ("CURVA" if self._mode == FanMode.CURVE else "AUTO"))
        )
        show_dot = (not self._service_connected) or (self._mode != FanMode.AUTO)

        pw = 80.0
        ph = 23.0
        px = w - pw - 2.0
        py = (h - ph) / 2.0

        draw_rounded_rect(cr, px, py, pw, ph, ph / 2.0)
        cr.set_source_rgb(*self._cur_pill_bg)
        cr.fill()

        cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        cr.set_font_size(10.0)
        text_ext = cr.text_extents(pill_text)

        if show_dot:
            pulse = 0.5 + 0.5 * math.sin(self._pulse_phase)
            dcx = px + 12.0
            dcy = py + ph / 2.0
            halo_r = 3.2 + pulse * 2.4
            halo_a = (110.0 * (1.0 - pulse * 0.65)) / 255.0
            cr.set_source_rgba(*self._cur_pill_text, halo_a)
            cr.arc(dcx, dcy, halo_r, 0.0, math.tau)
            cr.fill()

            cr.set_source_rgb(*self._cur_pill_text)
            cr.arc(dcx, dcy, 2.4, 0.0, math.tau)
            cr.fill()

            tx = px + 14.0 + (pw - 18.0 - text_ext.width) / 2.0 - text_ext.x_bearing
        else:
            tx = px + (pw - text_ext.width) / 2.0 - text_ext.x_bearing

        ty = py + (ph - text_ext.height) / 2.0 - text_ext.y_bearing
        cr.set_source_rgb(*self._cur_pill_text)
        cr.move_to(tx, ty)
        cr.show_text(pill_text)

    def _draw_card(self, _area: Gtk.DrawingArea, cr: cairo.Context, w: int, h: int) -> None:
        cr.set_antialias(cairo.ANTIALIAS_BEST)

        draw_rounded_rect(cr, 0.5, 0.5, w - 1.0, h - 1.0, 10.0)
        cr.set_source_rgb(*CARD_BG)
        cr.fill_preserve()
        cr.set_source_rgb(*CARD_BORDER)
        cr.set_line_width(1.0)
        cr.stroke()

        # Brillo animado sutil en el borde superior
        if self._service_connected and self._mode != FanMode.AUTO:
            pulse = 0.5 + 0.5 * math.sin(self._pulse_phase)
            glow_a = (45.0 + pulse * 35.0) / 255.0
            pat = cairo.LinearGradient(16.0, 0.0, w - 16.0, 0.0)
            pat.add_color_stop_rgba(0.0, *self._cur_accent, 0.0)
            pat.add_color_stop_rgba(0.5, *self._cur_accent, glow_a)
            pat.add_color_stop_rgba(1.0, *self._cur_accent, 0.0)
            cr.set_source(pat)
            cr.set_line_width(1.6)
            cr.move_to(16.0, 1.3)
            cr.line_to(w - 16.0, 1.3)
            cr.stroke()

        # Caja del ícono de ventilador giratorio
        ix, iy, isz = 14.0, 14.0, 40.0
        draw_rounded_rect(cr, ix, iy, isz, isz, 8.0)
        cr.set_source_rgb(*ICON_BOX_BG)
        cr.fill_preserve()
        if self._service_connected and self._fan_angular_speed > 5.0:
            speed_norm = clamp01(self._fan_angular_speed / 650.0)
            ring_a = (35.0 + speed_norm * 65.0) / 255.0
            cr.set_source_rgba(*self._cur_fan_col, ring_a)
            cr.set_line_width(1.0)
            cr.stroke()
        else:
            cr.new_path()

        draw_mini_fan(cr, ix + isz / 2.0, iy + isz / 2.0, 10.5, self._cur_fan_col, self._fan_angle)

        # Textos de título y telemetría
        prof = self._active_profile()
        title = (
            "Control 100% Manual"
            if self._mode == FanMode.MANUAL
            else (prof.name if self._mode == FanMode.CURVE else "Control Automático")
        )
        sub = f"{self._cpu_temp} °C  •  {self._fan_rpm} RPM" if self._service_connected else "Servicio sin iniciar"

        cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
        cr.set_font_size(13.0)
        cr.set_source_rgb(*TEXT_PRIMARY)
        cr.move_to(64.0, 29.0)
        cr.show_text(title)

        cr.set_font_size(11.5)
        cr.set_source_rgb(*TEXT_MUTED)
        cr.move_to(64.0, 48.0)
        cr.show_text(sub)

        # Lectura grande a la derecha (BIOS o XX%)
        if self._mode == FanMode.AUTO:
            cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
            cr.set_font_size(14.0)
            ext = cr.text_extents("BIOS")
            cr.set_source_rgb(*TEXT_MUTED)
            cr.move_to(w - 16.0 - ext.width - ext.x_bearing, 38.0)
            cr.show_text("BIOS")
        else:
            disp = max(0, min(100, int(round(self._display_percent))))
            num_str = str(disp)
            cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
            cr.set_font_size(20.0)
            num_ext = cr.text_extents(num_str)
            cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
            cr.set_font_size(12.5)
            sym_ext = cr.text_extents("%")

            sym_x = w - 16.0 - sym_ext.width - sym_ext.x_bearing
            num_x = sym_x - num_ext.width - 3.0 - num_ext.x_bearing

            cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
            cr.set_font_size(20.0)
            cr.set_source_rgb(*TEXT_PRIMARY)
            cr.move_to(num_x, 40.0)
            cr.show_text(num_str)

            cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
            cr.set_font_size(12.5)
            cr.set_source_rgb(*TEXT_MUTED)
            cr.move_to(sym_x, 39.0)
            cr.show_text("%")

    def _on_anim_tick(self) -> bool:
        now = time.monotonic()
        dt = max(0.004, min(0.05, now - self._last_tick))
        self._last_tick = now

        if not self.get_visible():
            return True

        # Rotación del ventilador con inercia
        target_ang = 0.0
        if self._service_connected:
            if self._fan_rpm > 0:
                target_ang = min(760.0, 110.0 + (self._fan_rpm / 5000.0) * 600.0)
            elif self._mode == FanMode.MANUAL and self._manual_percent > 0:
                target_ang = 90.0 + self._manual_percent * 5.4
            elif self._mode == FanMode.CURVE and self._applied_percent > 0:
                target_ang = 90.0 + self._applied_percent * 5.4

        self._fan_angular_speed = damp(self._fan_angular_speed, target_ang, 5.5, dt)
        if self._fan_angular_speed < 0.5 and target_ang == 0.0:
            self._fan_angular_speed = 0.0
        self._fan_angle = (self._fan_angle + self._fan_angular_speed * dt) % 360.0

        self._pulse_phase = (self._pulse_phase + dt * 3.4) % math.tau

        color_t = 1.0 - math.exp(-12.0 * dt)
        tgt_accent = ACCENT_GREEN if self._mode == FanMode.CURVE else ACCENT_BLUE
        tgt_fan = (
            ACCENT_BLUE
            if self._mode == FanMode.MANUAL
            else (ACCENT_GREEN if self._mode == FanMode.CURVE else (195 / 255, 200 / 255, 210 / 255))
        )
        tgt_pill_txt = (
            ACCENT_RED
            if not self._service_connected
            else (ACCENT_BLUE if self._mode == FanMode.MANUAL else (ACCENT_GREEN if self._mode == FanMode.CURVE else TEXT_MUTED))
        )
        tgt_pill_bg = (
            (54 / 255, 24 / 255, 28 / 255)
            if not self._service_connected
            else (
                (20 / 255, 50 / 255, 68 / 255)
                if self._mode == FanMode.MANUAL
                else ((18 / 255, 52 / 255, 42 / 255) if self._mode == FanMode.CURVE else (34 / 255, 35 / 255, 40 / 255))
            )
        )

        self._cur_accent = lerp_rgb(self._cur_accent, tgt_accent, color_t)
        self._cur_fan_col = lerp_rgb(self._cur_fan_col, tgt_fan, color_t)
        self._cur_pill_text = lerp_rgb(self._cur_pill_text, tgt_pill_txt, color_t)
        self._cur_pill_bg = lerp_rgb(self._cur_pill_bg, tgt_pill_bg, color_t)

        tgt_pct = float(self._applied_percent if self._mode == FanMode.CURVE else self._manual_percent)
        if self._slider.is_dragging:
            self._display_percent = tgt_pct
        else:
            self._display_percent = damp(self._display_percent, tgt_pct, 14.0, dt)
            if abs(self._display_percent - tgt_pct) < 0.15:
                self._display_percent = tgt_pct

        self._header_canvas.queue_draw()
        self._card_bg.queue_draw()
        self._mode_bar.step_animation(dt)
        if self._slider.get_visible():
            self._slider.step_animation(dt)
        if self._curve_row.get_visible():
            self._mini_curve.step_animation(dt, self._pulse_phase)
        return True

    def _on_poll_tick(self) -> bool:
        self.refresh_status()
        return True

    def set_mode(self, mode: FanMode) -> None:
        self._mode = mode
        self._mode_bar.set_mode_silently(mode)
        if mode == FanMode.AUTO:
            self._send_cmd_async("MODE AUTO")
        elif mode == FanMode.MANUAL:
            self._send_cmd_async(f"MODE MANUAL {self._manual_percent}")
        else:
            self._applied_percent = evaluate_curve(self._active_profile().points, self._cpu_temp)
            self._send_cmd_async("MODE CURVE")
        self._update_ui()

    def _on_slider_changed(self, value: int) -> None:
        self._manual_percent = value
        self._mode = FanMode.MANUAL
        self._mode_bar.set_mode_silently(FanMode.MANUAL)
        self._pending_manual = value

        if self._debounce_id:
            GLib.source_remove(self._debounce_id)
        self._debounce_id = GLib.timeout_add(65, self._flush_manual_speed)
        self._update_ui()

    def _flush_manual_speed(self) -> bool:
        self._debounce_id = 0
        if self._pending_manual >= 0:
            val = self._pending_manual
            self._pending_manual = -1
            self._send_cmd_async(f"MODE MANUAL {val}")
        return False

    def _on_switch_profile(self, _btn: Gtk.Button) -> None:
        if len(self._profiles) <= 1:
            self.open_curve_editor()
            return
        nxt = (self._active_profile_idx + 1) % len(self._profiles)
        self._active_profile_idx = nxt
        self._mode = FanMode.CURVE
        self._mode_bar.set_mode_silently(FanMode.CURVE)
        self._applied_percent = evaluate_curve(self._active_profile().points, self._cpu_temp)
        self._send_cmd_async(f"SET_PROFILE {nxt}")
        self._update_ui()

    def open_curve_editor(self) -> None:
        if self._editor is not None and self._editor.get_visible():
            self._editor.update_live(self._cpu_temp, self._profiles, self._active_profile_idx)
            self._editor.present()
            return

        self._editor = CurveEditorWindow(
            self,
            self._profiles,
            self._active_profile_idx,
            self._cpu_temp,
            self._on_profiles_saved,
        )
        self._editor.connect("close-request", lambda _w: setattr(self, "_editor", None) or False)
        self._editor.present()

    def _on_profiles_saved(self, new_profiles: List[CurveProfile], active_idx: int) -> None:
        self._profiles = new_profiles
        self._active_profile_idx = max(0, min(len(self._profiles) - 1, active_idx))
        self._mode = FanMode.CURVE
        self._mode_bar.set_mode_silently(FanMode.CURVE)
        self._applied_percent = evaluate_curve(self._active_profile().points, self._cpu_temp)
        payload = f"{self._active_profile_idx}|{serialize_profiles(self._profiles)}"
        self._send_cmd_async(f"SAVE_PROFILES {payload}")
        self._update_ui()

    def _send_cmd_async(self, cmd: str) -> None:
        def worker() -> None:
            try:
                send_ipc_command(cmd, timeout=0.8)
            except Exception:
                pass

        threading.Thread(target=worker, daemon=True).start()

    def refresh_status(self) -> None:
        def worker() -> None:
            connected = False
            temp = 0
            rpm = 0
            mode = self._mode
            manual_pct = self._manual_percent
            applied_pct = self._applied_percent
            active_idx = self._active_profile_idx
            profiles = self._profiles

            try:
                resp = send_ipc_command("STATUS", timeout=0.45)
                if resp.startswith("OK|"):
                    parts = resp.split("|")
                    if len(parts) >= 8:
                        connected = True
                        temp = int(parts[1])
                        rpm = int(parts[2])
                        m = int(parts[3])
                        if m in (0, 1, 2):
                            mode = FanMode(m)
                        manual_pct = int(parts[4])
                        applied_pct = int(parts[5])
                        active_idx = int(parts[6])
                        profiles = parse_profiles(parts[7])
            except Exception:
                connected = False

            GLib.idle_add(
                self._apply_status,
                connected,
                temp,
                rpm,
                mode,
                manual_pct,
                applied_pct,
                active_idx,
                profiles,
            )

        threading.Thread(target=worker, daemon=True).start()

    def _apply_status(
        self,
        connected: bool,
        temp: int,
        rpm: int,
        mode: FanMode,
        manual_pct: int,
        applied_pct: int,
        active_idx: int,
        profiles: List[CurveProfile],
    ) -> bool:
        self._service_connected = connected
        self._cpu_temp = temp
        self._fan_rpm = rpm

        if not self._slider.is_dragging and self._pending_manual < 0:
            self._mode = mode
            self._manual_percent = manual_pct
            self._applied_percent = applied_pct
            self._profiles = profiles
            self._active_profile_idx = max(0, min(len(self._profiles) - 1, active_idx))
            self._mode_bar.set_mode_silently(self._mode)
            self._slider.set_value_silently(self._manual_percent)

        if self._editor is not None:
            self._editor.update_live_temp(self._cpu_temp)

        self._update_ui()
        return False

    def _update_ui(self) -> None:
        is_curve = self._mode == FanMode.CURVE
        self._slider.set_visible(not is_curve)
        self._curve_row.set_visible(is_curve)
        self._slider.set_accent_active(self._mode == FanMode.MANUAL)

        prof = self._active_profile()
        if is_curve:
            short = prof.name[:9] + "…" if len(prof.name) > 10 else prof.name
            self._btn_switch_profile.set_label(f"{short} ↻")
            self._mini_curve.set_data(prof.points, self._cpu_temp)

        if not self._service_connected:
            footer = "Servicio zencool.service inactivo"
            self._footer_lbl.remove_css_class("zc-footer")
            self._footer_lbl.add_css_class("zc-footer-err")
        else:
            self._footer_lbl.remove_css_class("zc-footer-err")
            self._footer_lbl.add_css_class("zc-footer")
            if self._mode == FanMode.MANUAL:
                footer = (
                    "Ventilador detenido manualmente (0%)"
                    if self._manual_percent == 0
                    else f"Manual fijo al {self._manual_percent}%"
                )
            elif self._mode == FanMode.CURVE:
                footer = f'Curva "{prof.name}" • {self._applied_percent}% a {self._cpu_temp} °C'
            else:
                footer = "Modo automático (Linux / BIOS)"
        self._footer_lbl.set_label(footer)

        self._header_canvas.queue_draw()
        self._card_bg.queue_draw()

        pct = self._applied_percent if is_curve else self._manual_percent
        self._on_state_changed(self._mode, pct, prof.name, self._service_connected, self._manual_percent)


# =============================================================================
# Aplicación Adw.Application (instancia única + bandeja del sistema)
# =============================================================================
class ZenCoolApplication(Adw.Application):
    def __init__(self, start_hidden: bool = False) -> None:
        super().__init__(
            application_id="ar.emi.ZenCool",
            flags=Gio.ApplicationFlags.DEFAULT_FLAGS,
        )
        self._start_hidden = start_hidden
        self._window: Optional[ZenCoolWindow] = None
        self._tray: Optional[ZenCoolTrayIcon] = None
        self._holding = False

    def tray_active(self) -> bool:
        return bool(self._tray and self._tray.active)

    def do_startup(self) -> None:
        Adw.Application.do_startup(self)
        Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_DARK)

        provider = Gtk.CssProvider()
        if hasattr(provider, "load_from_string"):
            provider.load_from_string(APP_CSS)
        else:
            provider.load_from_data(APP_CSS.encode("utf-8"))
        display = Gdk.Display.get_default()
        if display:
            Gtk.StyleContext.add_provider_for_display(
                display,
                provider,
                Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
            )

        self._tray = ZenCoolTrayIcon(
            on_activate=self._toggle_window,
            on_auto=lambda: self._window and self._window.set_mode(FanMode.AUTO),
            on_manual=lambda: self._window and self._window.set_mode(FanMode.MANUAL),
            on_curve=lambda: self._window and self._window.set_mode(FanMode.CURVE),
            on_edit=self._open_editor,
            on_quit=self.quit_completely,
        )
        if self._tray.start():
            self.hold()
            self._holding = True

    def do_activate(self) -> None:
        first_time = self._window is None
        if self._window is None:
            self._window = ZenCoolWindow(self, self._on_state_changed)

        if first_time and self._start_hidden and self._holding:
            self._start_hidden = False
            return

        self._window.refresh_status()
        self._window.present()

    def _toggle_window(self) -> None:
        if self._window is None:
            self.activate()
            return
        if self._window.get_visible():
            self._window.hide()
        else:
            self._window.refresh_status()
            self._window.present()

    def _open_editor(self) -> None:
        if self._window is None:
            self.activate()
        if self._window is not None:
            self._window.open_curve_editor()

    def _on_state_changed(
        self,
        mode: FanMode,
        percent: int,
        profile_name: str,
        connected: bool,
        manual_percent: int,
    ) -> None:
        if self._tray:
            self._tray.update_state(mode, percent, profile_name, connected, manual_percent)

    def quit_completely(self) -> None:
        if self._window is not None:
            self._window.cleanup()
        if self._tray is not None:
            self._tray.stop()
        if self._holding:
            self.release()
            self._holding = False
        self.quit()


def _instance_already_running() -> bool:
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        res = bus.call_sync(
            "org.freedesktop.DBus",
            "/org/freedesktop/DBus",
            "org.freedesktop.DBus",
            "NameHasOwner",
            GLib.Variant("(s)", ("ar.emi.ZenCool",)),
            GLib.VariantType("(b)"),
            Gio.DBusCallFlags.NONE,
            500,
            None,
        )
        return bool(res.unpack()[0])
    except Exception:
        return False


def main() -> int:
    start_hidden = "--background" in sys.argv
    if start_hidden and _instance_already_running():
        return 0
    filtered_argv = [a for a in sys.argv if a != "--background"]
    app = ZenCoolApplication(start_hidden=start_hidden)
    return app.run(filtered_argv)


if __name__ == "__main__":
    raise SystemExit(main())
