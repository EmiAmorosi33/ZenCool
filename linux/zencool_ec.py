"""Driver de bajo nivel para el Embedded Controller (EC) de ASUS en Linux.

Protocolo idéntico a AsusWinIO64.dll / AsusSAIO.sys (IOCTL 0x80102070):
  - Puerto datos:          0x25C
  - Puerto comando/estado: 0x25D (bit 0 = OBF, bit 1 = IBF)
  - Preámbulo:             0xFF -> 0x25D
  - Comandos:
      0xBB [0x50]             -> versión de HealthyTable
      0xDD [0x02, reg, 0x00]  -> lectura de registro (tabla 2)
      0xDD [0x82, reg, val]   -> escritura de registro (tabla 2)

Sensores de telemetría:
  - Temperatura CPU: sysfs coretemp (Package id 0) con fallback a thermal_zone.
  - RPM ventilador:  sysfs hwmon asus (fan1_input) con fallback al tacómetro EC.
"""

from __future__ import annotations

import glob
import os
import threading
import time
from typing import Optional

PORT_DATA = 0x25C
PORT_CMD = 0x25D

BIT_OBF = 0x01
BIT_IBF = 0x02

PREAMBLE = 0xFF
CMD_VERSION = 0xBB
CMD_TABLE = 0xDD

TBL_READ = 0x02
TBL_WRITE = 0x82

REG_FAN_COUNT = 0x30
REG_FAN_MODE = 0x31
REG_FAN_INDEX = 0x32
REG_RPM_LO = 0x33
REG_RPM_HI = 0x34
REG_PWM_DUTY = 0x35

POLL_LIMIT = 1000
POLL_DELAY_S = 0.0001  # 100 us
TX_GAP_S = 0.005       # 5 ms entre transacciones EC


class AsusECController:
    def __init__(self, cmd_port: int = PORT_CMD, data_port: int = PORT_DATA) -> None:
        self.cmd_port = cmd_port
        self.data_port = data_port
        self._lock = threading.RLock()
        self._fd: int = -1
        self.ec_version: int = 0
        self.fan_count: int = 1
        self._asus_rpm_path: Optional[str] = None
        self._cpu_temp_path: Optional[str] = None
        self._discover_sysfs()

    def _discover_sysfs(self) -> None:
        self._asus_rpm_path = None
        self._cpu_temp_path = None

        for hw in sorted(glob.glob("/sys/class/hwmon/hwmon*")):
            try:
                name = open(os.path.join(hw, "name"), "r", encoding="utf-8").read().strip()
            except OSError:
                continue

            if name == "asus":
                cand = os.path.join(hw, "fan1_input")
                if os.path.exists(cand):
                    self._asus_rpm_path = cand
            elif name in ("coretemp", "k10temp", "zenpower"):
                # Preferir Package id 0 o Tctl/Tdie
                best = None
                for lbl_path in sorted(glob.glob(os.path.join(hw, "temp*_label"))):
                    try:
                        lbl = open(lbl_path, "r", encoding="utf-8").read().strip().lower()
                    except OSError:
                        continue
                    if any(k in lbl for k in ("package", "tctl", "tdie")):
                        inp = lbl_path.replace("_label", "_input")
                        if os.path.exists(inp):
                            best = inp
                            break
                if best is None:
                    t1 = os.path.join(hw, "temp1_input")
                    if os.path.exists(t1):
                        best = t1
                if best:
                    self._cpu_temp_path = best

        if self._cpu_temp_path is None:
            for tz in sorted(glob.glob("/sys/class/thermal/thermal_zone*")):
                try:
                    tname = open(os.path.join(tz, "type"), "r", encoding="utf-8").read().strip()
                except OSError:
                    continue
                if tname in ("x86_pkg_temp", "TCPU", "acpitz"):
                    cand = os.path.join(tz, "temp")
                    if os.path.exists(cand):
                        self._cpu_temp_path = cand
                        if tname in ("x86_pkg_temp", "TCPU"):
                            break

    def open(self) -> None:
        with self._lock:
            if self._fd >= 0:
                return
            self._fd = os.open("/dev/port", os.O_RDWR)
            try:
                st = self._status()
                if st == 0xFF:
                    raise RuntimeError("Puerto EC 0x25D devolvió 0xFF (no presente en esta placa)")
                ver = self._version()
                if ver in (0x00, 0xFF):
                    raise RuntimeError(f"Versión HealthyTable inválida: 0x{ver:02X}")
                cnt = self._read_reg(REG_FAN_COUNT)
                if cnt < 1 or cnt > 4:
                    raise RuntimeError(f"Cantidad de ventiladores inesperada: {cnt}")
                self.ec_version = ver
                self.fan_count = cnt
            except Exception:
                self.close()
                raise

    def close(self) -> None:
        with self._lock:
            if self._fd >= 0:
                try:
                    os.close(self._fd)
                except OSError:
                    pass
                self._fd = -1

    def _in8(self, port: int) -> int:
        return os.pread(self._fd, 1, port)[0]

    def _out8(self, port: int, val: int) -> None:
        os.pwrite(self._fd, bytes([val & 0xFF]), port)

    def _status(self) -> int:
        return self._in8(self.cmd_port)

    def _drain(self) -> None:
        for _ in range(POLL_LIMIT):
            if not (self._status() & BIT_OBF):
                return
            self._in8(self.data_port)
            time.sleep(POLL_DELAY_S)
        raise TimeoutError("OBF no se limpió")

    def _wait_ibf(self) -> None:
        for _ in range(POLL_LIMIT):
            if not (self._status() & BIT_IBF):
                return
            time.sleep(POLL_DELAY_S)
        raise TimeoutError("IBF nunca se limpió")

    def _wait_obf(self) -> None:
        for _ in range(POLL_LIMIT):
            if self._status() & BIT_OBF:
                return
            time.sleep(POLL_DELAY_S)
        raise TimeoutError("OBF nunca se activó")

    def _xact(self, cmd: int, payload: bytes, want_result: bool) -> Optional[int]:
        last_err: Optional[Exception] = None
        for _ in range(3):
            try:
                self._drain()
                self._wait_ibf()
                self._out8(self.cmd_port, PREAMBLE)
                self._wait_ibf()
                self._out8(self.cmd_port, cmd)
                for b in payload:
                    self._wait_ibf()
                    self._out8(self.data_port, b)
                self._wait_ibf()
                if not want_result:
                    return None
                self._wait_obf()
                return self._in8(self.data_port)
            except TimeoutError as e:
                last_err = e
                time.sleep(0.01)
        raise TimeoutError(f"Transacción EC falló tras 3 intentos: {last_err}")

    def _version(self) -> int:
        res = self._xact(CMD_VERSION, bytes([0x50]), want_result=True)
        assert res is not None
        time.sleep(TX_GAP_S)
        return res

    def _read_reg(self, reg: int) -> int:
        res = self._xact(CMD_TABLE, bytes([TBL_READ, reg, 0x00]), want_result=True)
        assert res is not None
        time.sleep(TX_GAP_S)
        return res

    def _write_reg(self, reg: int, val: int) -> None:
        self._xact(CMD_TABLE, bytes([TBL_WRITE, reg, val & 0xFF]), want_result=False)
        time.sleep(TX_GAP_S)

    def read_ec_mode(self) -> Optional[int]:
        with self._lock:
            if self._fd < 0:
                return None
            try:
                return self._read_reg(REG_FAN_MODE)
            except Exception:
                return None

    def apply_auto(self) -> None:
        with self._lock:
            if self._fd < 0:
                self.open()
            for i in range(self.fan_count):
                self._write_reg(REG_FAN_INDEX, i)
                self._write_reg(REG_FAN_MODE, 0)

    def apply_manual(self, percent: int) -> int:
        clamped = max(0, min(100, int(percent)))
        duty = int(round(clamped * 255.0 / 100.0))
        with self._lock:
            if self._fd < 0:
                self.open()
            for i in range(self.fan_count):
                self._write_reg(REG_FAN_INDEX, i)
                self._write_reg(REG_FAN_MODE, 1)
                self._write_reg(REG_FAN_INDEX, i)
                self._write_reg(REG_PWM_DUTY, duty)
        return clamped

    def read_cpu_temp(self) -> int:
        if self._cpu_temp_path is None:
            self._discover_sysfs()
        if self._cpu_temp_path:
            try:
                raw = int(open(self._cpu_temp_path, "r", encoding="utf-8").read().strip())
                return max(0, int(round(raw / 1000.0)))
            except (OSError, ValueError):
                pass
        return 0

    def read_fan_rpm(self) -> int:
        # Preferir sysfs asus-nb-wmi (rápido, sin tráfico en el bus EC)
        if self._asus_rpm_path:
            try:
                raw = open(self._asus_rpm_path, "r", encoding="utf-8").read().strip()
                if raw:
                    return max(0, int(raw))
            except (OSError, ValueError):
                pass

        # Fallback directo al tacómetro del EC
        with self._lock:
            if self._fd < 0:
                return 0
            try:
                self._write_reg(REG_FAN_INDEX, 0)
                hi = self._read_reg(REG_RPM_HI)
                lo = self._read_reg(REG_RPM_LO)
                return (hi << 8) | lo
            except Exception:
                return 0
