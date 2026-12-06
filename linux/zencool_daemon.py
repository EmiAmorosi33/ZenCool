#!/usr/bin/env python3
"""ZenCool Daemon para Linux (servicio systemd ejecutado como root).

Administra el Embedded Controller (EC) de ASUS por puertos 0x25C/0x25D,
ejecuta el loop de curvas cada 500 ms con histéresis, persiste la configuración
en /etc/zencool/config.txt y atiende comandos IPC por /run/zencool/zencool.sock.
"""

from __future__ import annotations

import logging
import os
import signal
import socket
import sys
import threading
import time
from typing import List

from zencool_common import (
    CONFIG_PATH,
    SOCKET_PATH,
    CurvePoint,
    CurveProfile,
    FanMode,
    default_curve,
    default_profiles,
    evaluate_curve,
    parse_curve,
    parse_profiles,
    serialize_profiles,
)
from zencool_ec import AsusECController

logging.basicConfig(
    level=logging.INFO,
    format="[%(levelname)s] zencool-daemon: %(message)s",
)
log = logging.getLogger("zencool")


class ZenCoolDaemon:
    def __init__(
        self,
        socket_path: str = SOCKET_PATH,
        config_path: str = CONFIG_PATH,
    ) -> None:
        self.socket_path = socket_path
        self.config_path = config_path
        self._lock = threading.RLock()
        self._running = False
        self._server_sock: socket.socket | None = None

        self.ec = AsusECController()
        self._mode: FanMode = FanMode.AUTO
        self._manual_percent: int = 50
        self._applied_percent: int = 0
        self._active_profile_idx: int = 0
        self._profiles: List[CurveProfile] = default_profiles(None)
        self._last_curve_apply: float = 0.0
        self._last_verify: float = 0.0
        self._last_wall: float = time.time()
        self._last_mono: float = time.monotonic()

    def _active_curve(self) -> List[CurvePoint]:
        if not self._profiles:
            self._profiles = default_profiles(None)
        if self._active_profile_idx < 0 or self._active_profile_idx >= len(self._profiles):
            self._active_profile_idx = 0
        return self._profiles[self._active_profile_idx].points

    def load_config(self) -> None:
        try:
            if not os.path.exists(self.config_path):
                self.save_config()
                return

            with open(self.config_path, "r", encoding="utf-8") as f:
                lines = f.readlines()

            legacy_curve = None
            has_profiles = False

            for raw in lines:
                line = raw.strip()
                if line.startswith("mode="):
                    try:
                        m = int(line[5:])
                        if m in (0, 1, 2):
                            self._mode = FanMode(m)
                    except ValueError:
                        pass
                elif line.startswith("manual="):
                    try:
                        self._manual_percent = max(0, min(100, int(line[7:])))
                    except ValueError:
                        pass
                elif line.startswith("activeProfile="):
                    try:
                        self._active_profile_idx = int(line[14:])
                    except ValueError:
                        pass
                elif line.startswith("profiles="):
                    self._profiles = parse_profiles(line[9:])
                    has_profiles = True
                elif line.startswith("curve="):
                    legacy_curve = line[6:]

            if not has_profiles:
                migrated = parse_curve(legacy_curve) if legacy_curve else default_curve()
                self._profiles = default_profiles(migrated)
                self._active_profile_idx = 0
                self.save_config()
            else:
                if self._active_profile_idx < 0 or self._active_profile_idx >= len(self._profiles):
                    self._active_profile_idx = 0
        except Exception as e:
            log.warning("No se pudo leer configuración (%s), usando valores por defecto", e)

    def save_config(self) -> None:
        try:
            parent = os.path.dirname(self.config_path)
            if parent:
                os.makedirs(parent, exist_ok=True)
            content = (
                f"mode={int(self._mode)}\n"
                f"manual={self._manual_percent}\n"
                f"activeProfile={self._active_profile_idx}\n"
                f"profiles={serialize_profiles(self._profiles)}\n"
            )
            tmp_path = self.config_path + ".tmp"
            with open(tmp_path, "w", encoding="utf-8") as f:
                f.write(content)
            os.replace(tmp_path, self.config_path)
        except Exception as e:
            log.warning("Error guardando configuración: %s", e)

    def _apply_auto_hw(self) -> None:
        self.ec.apply_auto()
        self._applied_percent = 0

    def _apply_manual_hw(self, pct: int) -> None:
        self._applied_percent = self.ec.apply_manual(pct)

    def apply_current_mode(self, force: bool) -> None:
        with self._lock:
            try:
                if self._mode == FanMode.AUTO:
                    if force:
                        self._apply_auto_hw()
                elif self._mode == FanMode.MANUAL:
                    self._apply_manual_hw(self._manual_percent)
                elif self._mode == FanMode.CURVE:
                    temp = self.ec.read_cpu_temp()
                    target = evaluate_curve(self._active_curve(), temp)
                    now = time.monotonic()
                    elapsed = now - self._last_curve_apply
                    should_update = (
                        force
                        or (target > self._applied_percent and (target - self._applied_percent >= 2 or elapsed >= 1.0))
                        or (target < self._applied_percent and (self._applied_percent - target >= 3 or elapsed >= 2.5))
                    )
                    if should_update:
                        self._apply_manual_hw(target)
                        self._last_curve_apply = now
            except Exception as e:
                log.error("Error aplicando modo en hardware: %s", e)

    def _control_loop(self) -> None:
        while self._running:
            time.sleep(0.5)
            if not self._running:
                break

            now_wall = time.time()
            now_mono = time.monotonic()
            wall_delta = now_wall - self._last_wall
            mono_delta = now_mono - self._last_mono
            self._last_wall = now_wall
            self._last_mono = now_mono

            resumed = abs(wall_delta - mono_delta) > 4.0

            with self._lock:
                if self._mode == FanMode.CURVE:
                    force_reapply = resumed
                    if not force_reapply and (now_mono - self._last_verify >= 5.0):
                        self._last_verify = now_mono
                        ec_m = self.ec.read_ec_mode()
                        if ec_m == 0:
                            log.info("EC volvió a Auto (ej. tras suspensión); reaplicando curva")
                            force_reapply = True
                    self.apply_current_mode(force_reapply)
                elif self._mode == FanMode.MANUAL:
                    need_reapply = resumed
                    if not need_reapply and (now_mono - self._last_verify >= 5.0):
                        self._last_verify = now_mono
                        ec_m = self.ec.read_ec_mode()
                        if ec_m == 0:
                            log.info("EC volvió a Auto (ej. tras suspensión); reaplicando manual %d%%", self._manual_percent)
                            need_reapply = True
                    if need_reapply:
                        self.apply_current_mode(True)

    def handle_command(self, raw_cmd: str) -> str:
        cmd = raw_cmd.strip()
        if not cmd:
            return "ERR empty"

        with self._lock:
            try:
                if cmd == "PING":
                    return "OK"

                if cmd == "STATUS":
                    temp = self.ec.read_cpu_temp()
                    rpm = self.ec.read_fan_rpm()
                    return (
                        f"OK|{temp}|{rpm}|{int(self._mode)}|{self._manual_percent}|"
                        f"{self._applied_percent}|{self._active_profile_idx}|"
                        f"{serialize_profiles(self._profiles)}"
                    )

                if cmd in ("AUTO", "MODE AUTO"):
                    self._mode = FanMode.AUTO
                    self._apply_auto_hw()
                    self.save_config()
                    return "OK"

                if cmd == "MODE CURVE":
                    self._mode = FanMode.CURVE
                    self.apply_current_mode(True)
                    self.save_config()
                    return "OK"

                if cmd.startswith("MODE MANUAL ") or cmd.startswith("SET "):
                    arg = cmd[12:] if cmd.startswith("MODE MANUAL ") else cmd[4:]
                    try:
                        pct = int(arg.strip())
                    except ValueError:
                        return "ERR invalid_percent"
                    self._manual_percent = max(0, min(100, pct))
                    self._mode = FanMode.MANUAL
                    self._apply_manual_hw(self._manual_percent)
                    self.save_config()
                    return "OK"

                if cmd.startswith("SET_PROFILE "):
                    try:
                        idx = int(cmd[12:].strip())
                    except ValueError:
                        return "ERR invalid_profile"
                    if 0 <= idx < len(self._profiles):
                        self._active_profile_idx = idx
                        self._mode = FanMode.CURVE
                        self.apply_current_mode(True)
                        self.save_config()
                        return "OK"
                    return "ERR invalid_profile"

                if cmd.startswith("SAVE_PROFILES "):
                    payload = cmd[14:].strip()
                    sep = payload.find("|")
                    if sep > 0:
                        try:
                            idx = int(payload[:sep])
                        except ValueError:
                            return "ERR invalid_profiles"
                        self._profiles = parse_profiles(payload[sep + 1 :])
                        self._active_profile_idx = max(0, min(len(self._profiles) - 1, idx))
                        self._mode = FanMode.CURVE
                        self.apply_current_mode(True)
                        self.save_config()
                        return "OK"
                    return "ERR invalid_profiles"

                return "ERR unknown"
            except Exception as e:
                return f"ERR {e}"

    def _serve_client(self, conn: socket.socket) -> None:
        try:
            conn.settimeout(2.0)
            data = b""
            while b"\n" not in data and len(data) < 8192:
                chunk = conn.recv(1024)
                if not chunk:
                    break
                data += chunk
            line = data.decode("utf-8", errors="replace").splitlines()[0] if data else ""
            resp = self.handle_command(line)
            conn.sendall((resp + "\n").encode("utf-8"))
        except Exception as e:
            log.debug("Error atendiendo cliente IPC: %s", e)
        finally:
            try:
                conn.close()
            except OSError:
                pass

    def _setup_socket(self) -> socket.socket:
        sock_dir = os.path.dirname(self.socket_path)
        if sock_dir:
            os.makedirs(sock_dir, mode=0o755, exist_ok=True)
        if os.path.exists(self.socket_path):
            os.unlink(self.socket_path)
        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        srv.bind(self.socket_path)
        os.chmod(self.socket_path, 0o666)
        srv.listen(8)
        srv.settimeout(0.5)
        return srv

    def run(self) -> int:
        if os.geteuid() != 0:
            log.error("zencool_daemon requiere ejecutarse como root (servicio systemd)")
            return 1

        try:
            self.ec.open()
            log.info(
                "EC ASUS inicializado (HealthyTable v0x%02X, fans=%d)",
                self.ec.ec_version,
                self.ec.fan_count,
            )
        except Exception as e:
            log.error("No se pudo inicializar el EC de ASUS: %s", e)
            return 2

        self.load_config()
        self.apply_current_mode(True)

        self._server_sock = self._setup_socket()
        self._running = True

        ctrl_thread = threading.Thread(target=self._control_loop, daemon=True)
        ctrl_thread.start()

        log.info("Escuchando IPC en %s (modo=%s)", self.socket_path, self._mode.name)

        try:
            while self._running:
                try:
                    conn, _ = self._server_sock.accept()
                except socket.timeout:
                    continue
                except OSError:
                    if not self._running:
                        break
                    continue
                t = threading.Thread(target=self._serve_client, args=(conn,), daemon=True)
                t.start()
        finally:
            self.stop()

        return 0

    def stop(self) -> None:
        if not self._running and self._server_sock is None:
            return
        self._running = False
        if self._server_sock is not None:
            try:
                self._server_sock.close()
            except OSError:
                pass
            self._server_sock = None
        if os.path.exists(self.socket_path):
            try:
                os.unlink(self.socket_path)
            except OSError:
                pass
        with self._lock:
            try:
                log.info("Restaurando ventiladores a modo Automático (BIOS)...")
                self.ec.apply_auto()
            except Exception as e:
                log.warning("No se pudo restaurar Auto al salir: %s", e)
            self.ec.close()


def main() -> int:
    daemon = ZenCoolDaemon()

    def _on_signal(signum: int, _frame: object) -> None:
        log.info("Señal %d recibida; cerrando ZenCool daemon...", signum)
        daemon._running = False

    signal.signal(signal.SIGTERM, _on_signal)
    signal.signal(signal.SIGINT, _on_signal)
    return daemon.run()


if __name__ == "__main__":
    raise SystemExit(main())
