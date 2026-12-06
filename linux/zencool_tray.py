"""Ícono de bandeja del sistema (StatusNotifierItem + DBusMenu) nativo vía Gio.DBus.

Funciona en GNOME (con AppIndicator / KStatusNotifierItem), KDE Plasma y barras Wayland
sin requerir GTK3 ni libayatana-appindicator.
"""

from __future__ import annotations

import math
import os
from typing import Callable, Dict, List, Optional, Tuple

import cairo
from gi.repository import Gio, GLib

from zencool_common import FanMode

SNI_XML = """
<node>
  <interface name="org.kde.StatusNotifierItem">
    <property name="Category" type="s" access="read"/>
    <property name="Id" type="s" access="read"/>
    <property name="Title" type="s" access="read"/>
    <property name="Status" type="s" access="read"/>
    <property name="WindowId" type="i" access="read"/>
    <property name="IconName" type="s" access="read"/>
    <property name="IconThemePath" type="s" access="read"/>
    <property name="IconPixmap" type="a(iiay)" access="read"/>
    <property name="Menu" type="o" access="read"/>
    <property name="ItemIsMenu" type="b" access="read"/>
    <property name="ToolTip" type="(sa(iiay)ss)" access="read"/>
    <method name="Activate">
      <arg name="x" type="i" direction="in"/>
      <arg name="y" type="i" direction="in"/>
    </method>
    <method name="SecondaryActivate">
      <arg name="x" type="i" direction="in"/>
      <arg name="y" type="i" direction="in"/>
    </method>
    <method name="ContextMenu">
      <arg name="x" type="i" direction="in"/>
      <arg name="y" type="i" direction="in"/>
    </method>
    <method name="Scroll">
      <arg name="delta" type="i" direction="in"/>
      <arg name="orientation" type="s" direction="in"/>
    </method>
    <signal name="NewTitle"/>
    <signal name="NewIcon"/>
    <signal name="NewToolTip"/>
    <signal name="NewStatus">
      <arg name="status" type="s"/>
    </signal>
  </interface>
</node>
"""

DBUSMENU_XML = """
<node>
  <interface name="com.canonical.dbusmenu">
    <property name="Version" type="u" access="read"/>
    <property name="TextDirection" type="s" access="read"/>
    <property name="Status" type="s" access="read"/>
    <property name="IconThemePath" type="as" access="read"/>
    <method name="GetLayout">
      <arg name="parentId" type="i" direction="in"/>
      <arg name="recursionDepth" type="i" direction="in"/>
      <arg name="propertyNames" type="as" direction="in"/>
      <arg name="revision" type="u" direction="out"/>
      <arg name="layout" type="(ia{sv}av)" direction="out"/>
    </method>
    <method name="GetGroupProperties">
      <arg name="ids" type="ai" direction="in"/>
      <arg name="propertyNames" type="as" direction="in"/>
      <arg name="properties" type="a(ia{sv})" direction="out"/>
    </method>
    <method name="GetProperty">
      <arg name="id" type="i" direction="in"/>
      <arg name="name" type="s" direction="in"/>
      <arg name="value" type="v" direction="out"/>
    </method>
    <method name="Event">
      <arg name="id" type="i" direction="in"/>
      <arg name="eventId" type="s" direction="in"/>
      <arg name="data" type="v" direction="in"/>
      <arg name="timestamp" type="u" direction="in"/>
    </method>
    <method name="EventGroup">
      <arg name="events" type="a(isvu)" direction="in"/>
      <arg name="idErrors" type="ai" direction="out"/>
    </method>
    <method name="AboutToShow">
      <arg name="id" type="i" direction="in"/>
      <arg name="needUpdate" type="b" direction="out"/>
    </method>
    <method name="AboutToShowGroup">
      <arg name="ids" type="ai" direction="in"/>
      <arg name="updatesNeeded" type="ai" direction="out"/>
      <arg name="idErrors" type="ai" direction="out"/>
    </method>
    <signal name="LayoutUpdated">
      <arg name="revision" type="u"/>
      <arg name="parent" type="i"/>
    </signal>
  </interface>
</node>
"""


def _render_fan_surface(
    size: int,
    ring_rgb: Tuple[float, float, float],
    blade_rgb: Tuple[float, float, float],
) -> cairo.ImageSurface:
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, size, size)
    cr = cairo.Context(surf)
    cr.set_antialias(cairo.ANTIALIAS_BEST)
    cr.scale(size / 32.0, size / 32.0)

    # Anillo exterior
    cr.set_source_rgba(ring_rgb[0], ring_rgb[1], ring_rgb[2], 1.0)
    cr.set_line_width(2.2)
    cr.arc(16.0, 16.0, 13.0, 0.0, math.tau)
    cr.stroke()

    # 3 aspas curvas idénticas a ZenCool Windows
    cr.set_source_rgba(blade_rgb[0], blade_rgb[1], blade_rgb[2], 1.0)
    for i in range(3):
        cr.save()
        cr.translate(16.0, 16.0)
        cr.rotate(math.radians(i * 120.0))
        cr.move_to(0.0, -2.0)
        cr.curve_to(6.0, -4.0, 9.0, -10.0, 2.0, -11.0)
        cr.curve_to(-2.0, -11.0, -3.0, -5.0, 0.0, -2.0)
        cr.close_path()
        cr.fill()
        cr.restore()

    # Centro del ventilador
    cr.arc(16.0, 16.0, 2.6, 0.0, math.tau)
    cr.fill()

    surf.flush()
    return surf


def _surface_to_sni_argb(surf: cairo.ImageSurface) -> Tuple[int, int, bytes]:
    w = surf.get_width()
    h = surf.get_height()
    raw = bytes(surf.get_data())
    # Cairo ARGB32 en little-endian almacena bytes [B, G, R, A] por píxel;
    # StatusNotifierItem espera [A, R, G, B] en big-endian (network byte order).
    out = bytearray(len(raw))
    out[0::4] = raw[3::4]  # A
    out[1::4] = raw[2::4]  # R
    out[2::4] = raw[1::4]  # G
    out[3::4] = raw[0::4]  # B
    return w, h, bytes(out)


class ZenCoolTrayIcon:
    MENU_OPEN = 1
    MENU_SEP1 = 2
    MENU_AUTO = 3
    MENU_MANUAL = 4
    MENU_CURVE = 5
    MENU_EDIT = 6
    MENU_SEP2 = 7
    MENU_QUIT = 8

    def __init__(
        self,
        on_activate: Callable[[], None],
        on_auto: Callable[[], None],
        on_manual: Callable[[], None],
        on_curve: Callable[[], None],
        on_edit: Callable[[], None],
        on_quit: Callable[[], None],
    ) -> None:
        self._callbacks = {
            self.MENU_OPEN: on_activate,
            self.MENU_AUTO: on_auto,
            self.MENU_MANUAL: on_manual,
            self.MENU_CURVE: on_curve,
            self.MENU_EDIT: on_edit,
            self.MENU_QUIT: on_quit,
        }
        self._on_activate = on_activate
        self._bus: Optional[Gio.DBusConnection] = None
        self._sni_reg_id: int = 0
        self._menu_reg_id: int = 0
        self._bus_name_id: int = 0
        self._watcher_sub_id: int = 0
        self._active: bool = False
        self._revision: int = 1

        self._mode: FanMode = FanMode.AUTO
        self._manual_percent: int = 50
        self._tooltip_title: str = "ZenCool"
        self._tooltip_body: str = "ZenCool: Automático"
        self._icon_dir = os.path.join(
            os.environ.get("XDG_CACHE_HOME", os.path.expanduser("~/.cache")),
            "zencool",
            "icons",
        )
        self._icon_names: Dict[FanMode, str] = {
            FanMode.AUTO: "zencool-tray-auto",
            FanMode.MANUAL: "zencool-tray-manual",
            FanMode.CURVE: "zencool-tray-curve",
        }
        self._pixmaps: Dict[FanMode, Tuple[int, int, bytes]] = {}
        self._prepare_icons()

    @property
    def active(self) -> bool:
        return self._active

    def _prepare_icons(self) -> None:
        os.makedirs(self._icon_dir, exist_ok=True)
        palette = {
            FanMode.AUTO: ((180 / 255, 188 / 255, 200 / 255), (220 / 255, 225 / 255, 235 / 255)),
            FanMode.MANUAL: ((56 / 255, 189 / 255, 248 / 255), (56 / 255, 189 / 255, 248 / 255)),
            FanMode.CURVE: ((52 / 255, 211 / 255, 153 / 255), (52 / 255, 211 / 255, 153 / 255)),
        }
        for mode, (ring_rgb, blade_rgb) in palette.items():
            surf32 = _render_fan_surface(32, ring_rgb, blade_rgb)
            self._pixmaps[mode] = _surface_to_sni_argb(surf32)
            surf48 = _render_fan_surface(48, ring_rgb, blade_rgb)
            png_path = os.path.join(self._icon_dir, f"{self._icon_names[mode]}.png")
            try:
                surf48.write_to_png(png_path)
            except Exception:
                pass

    def start(self) -> bool:
        try:
            self._bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        except Exception:
            return False

        sni_info = Gio.DBusNodeInfo.new_for_xml(SNI_XML).interfaces[0]
        menu_info = Gio.DBusNodeInfo.new_for_xml(DBUSMENU_XML).interfaces[0]

        self._sni_reg_id = self._bus.register_object(
            "/StatusNotifierItem",
            sni_info,
            self._handle_sni_call,
            self._handle_sni_get_prop,
            None,
        )
        self._menu_reg_id = self._bus.register_object(
            "/MenuBar",
            menu_info,
            self._handle_menu_call,
            self._handle_menu_get_prop,
            None,
        )

        self._bus_name = f"org.kde.StatusNotifierItem-{os.getpid()}-1"
        self._bus_name_id = Gio.bus_own_name_on_connection(
            self._bus,
            self._bus_name,
            Gio.BusNameOwnerFlags.NONE,
            self._on_name_acquired,
            None,
        )

        # Re-registrar si el StatusNotifierWatcher reinicia (ej. recarga de shell)
        self._watcher_sub_id = self._bus.signal_subscribe(
            "org.freedesktop.DBus",
            "org.freedesktop.DBus",
            "NameOwnerChanged",
            "/org/freedesktop/DBus",
            "org.kde.StatusNotifierWatcher",
            Gio.DBusSignalFlags.NONE,
            self._on_watcher_owner_changed,
            None,
        )
        return True

    def _on_name_acquired(self, _conn: Gio.DBusConnection, _name: str) -> None:
        self._register_with_watcher()

    def _on_watcher_owner_changed(
        self,
        _conn: Gio.DBusConnection,
        _sender: str,
        _path: str,
        _iface: str,
        _signal: str,
        params: GLib.Variant,
        _user_data: object,
    ) -> None:
        _name, _old_owner, new_owner = params.unpack()
        if new_owner:
            self._register_with_watcher()

    def _register_with_watcher(self) -> None:
        if not self._bus:
            return
        try:
            self._bus.call_sync(
                "org.kde.StatusNotifierWatcher",
                "/StatusNotifierWatcher",
                "org.kde.StatusNotifierWatcher",
                "RegisterStatusNotifierItem",
                GLib.Variant("(s)", (self._bus_name,)),
                None,
                Gio.DBusCallFlags.NONE,
                1000,
                None,
            )
            self._active = True
        except Exception:
            self._active = False

    def stop(self) -> None:
        if self._bus:
            if self._watcher_sub_id:
                self._bus.signal_unsubscribe(self._watcher_sub_id)
                self._watcher_sub_id = 0
            if self._sni_reg_id:
                self._bus.unregister_object(self._sni_reg_id)
                self._sni_reg_id = 0
            if self._menu_reg_id:
                self._bus.unregister_object(self._menu_reg_id)
                self._menu_reg_id = 0
        if self._bus_name_id:
            Gio.bus_unown_name(self._bus_name_id)
            self._bus_name_id = 0
        self._active = False

    def update_state(
        self,
        mode: FanMode,
        percent: int,
        profile_name: str,
        connected: bool,
        manual_percent: Optional[int] = None,
    ) -> None:
        mode_changed = mode != self._mode
        self._mode = mode
        manual_changed = False
        if manual_percent is not None and manual_percent != self._manual_percent:
            self._manual_percent = manual_percent
            manual_changed = True

        if not connected:
            new_tip = "ZenCool: Servicio inactivo"
        elif mode == FanMode.MANUAL:
            new_tip = f"ZenCool: Manual ({percent}%)"
        elif mode == FanMode.CURVE:
            new_tip = f"ZenCool: {profile_name} ({percent}%)"
        else:
            new_tip = "ZenCool: Automático"

        tip_changed = new_tip != self._tooltip_body
        self._tooltip_body = new_tip

        if not self._bus or not self._active:
            return

        if mode_changed:
            try:
                self._bus.emit_signal(
                    None,
                    "/StatusNotifierItem",
                    "org.kde.StatusNotifierItem",
                    "NewIcon",
                    None,
                )
            except Exception:
                pass

        if mode_changed or manual_changed:
            self._revision += 1
            try:
                self._bus.emit_signal(
                    None,
                    "/MenuBar",
                    "com.canonical.dbusmenu",
                    "LayoutUpdated",
                    GLib.Variant("(ui)", (self._revision, 0)),
                )
            except Exception:
                pass

        if tip_changed:
            try:
                self._bus.emit_signal(
                    None,
                    "/StatusNotifierItem",
                    "org.kde.StatusNotifierItem",
                    "NewToolTip",
                    None,
                )
            except Exception:
                pass

    def _handle_sni_call(
        self,
        _conn: Gio.DBusConnection,
        _sender: str,
        _path: str,
        _iface: str,
        method: str,
        _params: GLib.Variant,
        invocation: Gio.DBusMethodInvocation,
    ) -> None:
        if method in ("Activate", "SecondaryActivate"):
            GLib.idle_add(self._on_activate)
        invocation.return_value(None)

    def _handle_sni_get_prop(
        self,
        _conn: Gio.DBusConnection,
        _sender: str,
        _path: str,
        _iface: str,
        prop: str,
    ) -> GLib.Variant:
        if prop == "Category":
            return GLib.Variant("s", "Hardware")
        if prop == "Id":
            return GLib.Variant("s", "zencool")
        if prop == "Title":
            return GLib.Variant("s", "ZenCool")
        if prop == "Status":
            return GLib.Variant("s", "Active")
        if prop == "WindowId":
            return GLib.Variant("i", 0)
        if prop == "IconName":
            return GLib.Variant("s", self._icon_names[self._mode])
        if prop == "IconThemePath":
            return GLib.Variant("s", self._icon_dir)
        if prop == "IconPixmap":
            w, h, data = self._pixmaps[self._mode]
            return GLib.Variant("a(iiay)", [(w, h, list(data))])
        if prop == "Menu":
            return GLib.Variant("o", "/MenuBar")
        if prop == "ItemIsMenu":
            return GLib.Variant("b", False)
        if prop == "ToolTip":
            return GLib.Variant("(sa(iiay)ss)", ("", [], self._tooltip_title, self._tooltip_body))
        return GLib.Variant("s", "")

    def _menu_items(self) -> List[Tuple[int, Dict[str, GLib.Variant]]]:
        return [
            (self.MENU_OPEN, {"label": GLib.Variant("s", "Abrir control"), "enabled": GLib.Variant("b", True), "visible": GLib.Variant("b", True)}),
            (self.MENU_SEP1, {"type": GLib.Variant("s", "separator"), "visible": GLib.Variant("b", True)}),
            (
                self.MENU_AUTO,
                {
                    "label": GLib.Variant("s", "Modo Automático"),
                    "toggle-type": GLib.Variant("s", "radio"),
                    "toggle-state": GLib.Variant("i", 1 if self._mode == FanMode.AUTO else 0),
                    "enabled": GLib.Variant("b", True),
                    "visible": GLib.Variant("b", True),
                },
            ),
            (
                self.MENU_MANUAL,
                {
                    "label": GLib.Variant("s", f"Modo Manual ({self._manual_percent}%)"),
                    "toggle-type": GLib.Variant("s", "radio"),
                    "toggle-state": GLib.Variant("i", 1 if self._mode == FanMode.MANUAL else 0),
                    "enabled": GLib.Variant("b", True),
                    "visible": GLib.Variant("b", True),
                },
            ),
            (
                self.MENU_CURVE,
                {
                    "label": GLib.Variant("s", "Modo Curva"),
                    "toggle-type": GLib.Variant("s", "radio"),
                    "toggle-state": GLib.Variant("i", 1 if self._mode == FanMode.CURVE else 0),
                    "enabled": GLib.Variant("b", True),
                    "visible": GLib.Variant("b", True),
                },
            ),
            (self.MENU_EDIT, {"label": GLib.Variant("s", "Editar curvas..."), "enabled": GLib.Variant("b", True), "visible": GLib.Variant("b", True)}),
            (self.MENU_SEP2, {"type": GLib.Variant("s", "separator"), "visible": GLib.Variant("b", True)}),
            (self.MENU_QUIT, {"label": GLib.Variant("s", "Salir"), "enabled": GLib.Variant("b", True), "visible": GLib.Variant("b", True)}),
        ]

    def _build_layout(self, parent_id: int) -> GLib.Variant:
        if parent_id == 0:
            children = [
                GLib.Variant("(ia{sv}av)", (item_id, props, []))
                for item_id, props in self._menu_items()
            ]
            return GLib.Variant(
                "(ia{sv}av)",
                (0, {"children-display": GLib.Variant("s", "submenu")}, children),
            )
        for item_id, props in self._menu_items():
            if item_id == parent_id:
                return GLib.Variant("(ia{sv}av)", (item_id, props, []))
        return GLib.Variant("(ia{sv}av)", (parent_id, {}, []))

    def _handle_menu_get_prop(
        self,
        _conn: Gio.DBusConnection,
        _sender: str,
        _path: str,
        _iface: str,
        prop: str,
    ) -> GLib.Variant:
        if prop == "Version":
            return GLib.Variant("u", 3)
        if prop == "TextDirection":
            return GLib.Variant("s", "ltr")
        if prop == "Status":
            return GLib.Variant("s", "normal")
        if prop == "IconThemePath":
            return GLib.Variant("as", [self._icon_dir])
        return GLib.Variant("s", "")

    def _handle_menu_call(
        self,
        _conn: Gio.DBusConnection,
        _sender: str,
        _path: str,
        _iface: str,
        method: str,
        params: GLib.Variant,
        invocation: Gio.DBusMethodInvocation,
    ) -> None:
        if method == "GetLayout":
            parent_id, _depth, _props = params.unpack()
            layout = self._build_layout(parent_id)
            res = GLib.Variant.new_tuple(GLib.Variant("u", self._revision), layout)
            invocation.return_value(res)
        elif method == "GetGroupProperties":
            ids, _props = params.unpack()
            items = {i: p for i, p in self._menu_items()}
            res = [(i, items[i]) for i in ids if i in items]
            invocation.return_value(GLib.Variant("(a(ia{sv}))", (res,)))
        elif method == "GetProperty":
            item_id, name = params.unpack()
            items = {i: p for i, p in self._menu_items()}
            val = items.get(item_id, {}).get(name, GLib.Variant("s", ""))
            invocation.return_value(GLib.Variant("(v)", (val,)))
        elif method == "Event":
            item_id, event_id, _data, _ts = params.unpack()
            if event_id == "clicked" and item_id in self._callbacks:
                GLib.idle_add(self._callbacks[item_id])
            invocation.return_value(None)
        elif method == "EventGroup":
            events = params.unpack()[0]
            for item_id, event_id, _data, _ts in events:
                if event_id == "clicked" and item_id in self._callbacks:
                    GLib.idle_add(self._callbacks[item_id])
            invocation.return_value(GLib.Variant("(ai)", ([],)))
        elif method == "AboutToShow":
            invocation.return_value(GLib.Variant("(b)", (False,)))
        elif method == "AboutToShowGroup":
            invocation.return_value(GLib.Variant("(aiai)", ([], [])))
        else:
            invocation.return_value(None)
