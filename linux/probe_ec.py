#!/usr/bin/env python3
"""
ZenCool Linux — Diagnóstico del Embedded Controller (EC) de ASUS (puertos 0x25C/0x25D).

Implementa el mismo protocolo que AsusWinIO64.dll / AsusSAIO.sys (IOCTL 0x80102070):
  - Puerto datos:          0x25C
  - Puerto comando/estado: 0x25D (bit 0 = OBF, bit 1 = IBF)
  - Preámbulo:             0xFF -> 0x25D
  - Comandos:
      0xBB [0x50]             -> versión de HealthyTable
      0xDD [0x02, reg, 0x00]  -> lectura de registro de tabla 2
      0xDD [0x82, reg, val]   -> escritura de registro de tabla 2

Uso:
  sudo python3 linux/probe_ec.py              # Solo lectura (seguro, no cambia ventiladores)
  sudo python3 linux/probe_ec.py --test-write # Prueba breve (65% -> 0% -> Auto) con restauración garantizada
"""

from __future__ import annotations

import argparse
import glob
import os
import sys
import time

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
WRITE_GAP_S = 0.005    # 5 ms entre escrituras


class AsusEC:
    def __init__(self, cmd_port: int = PORT_CMD, data_port: int = PORT_DATA):
        self.cmd_port = cmd_port
        self.data_port = data_port
        self.fd = os.open("/dev/port", os.O_RDWR)

    def close(self) -> None:
        if self.fd >= 0:
            os.close(self.fd)
            self.fd = -1

    def __enter__(self) -> "AsusEC":
        return self

    def __exit__(self, *args) -> None:
        self.close()

    def in8(self, port: int) -> int:
        return os.pread(self.fd, 1, port)[0]

    def out8(self, port: int, val: int) -> None:
        os.pwrite(self.fd, bytes([val & 0xFF]), port)

    def status(self) -> int:
        return self.in8(self.cmd_port)

    def _drain(self) -> None:
        for _ in range(POLL_LIMIT):
            if not (self.status() & BIT_OBF):
                return
            self.in8(self.data_port)
            time.sleep(POLL_DELAY_S)
        raise TimeoutError("OBF no se limpió (drain)")

    def _wait_ibf(self) -> None:
        for _ in range(POLL_LIMIT):
            if not (self.status() & BIT_IBF):
                return
            time.sleep(POLL_DELAY_S)
        raise TimeoutError("IBF nunca se limpió")

    def _wait_obf(self) -> None:
        for _ in range(POLL_LIMIT):
            if self.status() & BIT_OBF:
                return
            time.sleep(POLL_DELAY_S)
        raise TimeoutError("OBF nunca se activó")

    def xact(self, cmd: int, payload: bytes, want_result: bool) -> int | None:
        last_err: Exception | None = None
        for _ in range(3):
            try:
                self._drain()
                self._wait_ibf()
                self.out8(self.cmd_port, PREAMBLE)
                self._wait_ibf()
                self.out8(self.cmd_port, cmd)
                for b in payload:
                    self._wait_ibf()
                    self.out8(self.data_port, b)
                self._wait_ibf()
                if not want_result:
                    return None
                self._wait_obf()
                return self.in8(self.data_port)
            except TimeoutError as e:
                last_err = e
                time.sleep(0.01)
        raise TimeoutError(f"Transacción EC falló tras 3 intentos: {last_err}")

    def version(self) -> int:
        res = self.xact(CMD_VERSION, bytes([0x50]), want_result=True)
        assert res is not None
        return res

    def read_reg(self, reg: int) -> int:
        res = self.xact(CMD_TABLE, bytes([TBL_READ, reg, 0x00]), want_result=True)
        assert res is not None
        time.sleep(WRITE_GAP_S)
        return res

    def write_reg(self, reg: int, val: int) -> None:
        self.xact(CMD_TABLE, bytes([TBL_WRITE, reg, val]), want_result=False)
        time.sleep(WRITE_GAP_S)

    def select_fan(self, idx: int) -> None:
        self.write_reg(REG_FAN_INDEX, idx)

    def read_rpm(self) -> int:
        hi = self.read_reg(REG_RPM_HI)
        lo = self.read_reg(REG_RPM_LO)
        return (hi << 8) | lo

    def try_read_reg(self, reg: int) -> tuple[int | None, str | None]:
        try:
            return self.read_reg(reg), None
        except Exception as e:
            return None, str(e)

    def set_auto(self) -> None:
        self.write_reg(REG_FAN_MODE, 0)

    def set_manual_duty(self, fan_count: int, duty: int) -> None:
        duty = max(0, min(255, duty))
        for i in range(fan_count):
            self.select_fan(i)
            self.write_reg(REG_FAN_MODE, 1)
            self.select_fan(i)
            self.write_reg(REG_PWM_DUTY, duty)


def read_hwmon_info() -> tuple[int | None, float | None]:
    fan_rpm = None
    cpu_temp = None
    for hw in sorted(glob.glob("/sys/class/hwmon/hwmon*")):
        try:
            name = open(os.path.join(hw, "name")).read().strip()
        except OSError:
            continue
        if name == "asus":
            p = os.path.join(hw, "fan1_input")
            if os.path.exists(p):
                try:
                    fan_rpm = int(open(p).read().strip())
                except (OSError, ValueError):
                    pass
        elif name == "coretemp":
            p = os.path.join(hw, "temp1_input")
            if os.path.exists(p):
                try:
                    cpu_temp = int(open(p).read().strip()) / 1000.0
                except (OSError, ValueError):
                    pass
    return fan_rpm, cpu_temp


def main() -> int:
    parser = argparse.ArgumentParser(description="Diagnóstico EC ASUS para ZenCool Linux")
    parser.add_argument(
        "--test-write",
        action="store_true",
        help="Prueba escritura controlada: 65%% (4s) -> 0%% (4s) -> Auto (restauración garantizada)",
    )
    args = parser.parse_args()

    if os.geteuid() != 0:
        print("Error: este script necesita root para leer /dev/port (ejecutá con sudo).", file=sys.stderr)
        return 1

    hw_rpm, hw_temp = read_hwmon_info()
    print(f"[sysfs] hwmon asus fan1_input = {hw_rpm} RPM | coretemp Package = {hw_temp} °C")

    try:
        with AsusEC() as ec:
            st = ec.status()
            print(f"[EC 0x25D] Estado inicial = 0x{st:02X}")
            if st == 0xFF:
                print(
                    "El puerto 0x25D devolvió 0xFF (bus flotante / puerto no presente en esta placa).",
                    file=sys.stderr,
                )
                return 2

            ver = ec.version()
            print(f"[EC 0xBB 0x50] HealthyTable versión = 0x{ver:02X} ({ver})")
            if ver in (0x00, 0xFF):
                print("Versión de HealthyTable inválida; abortando sin tocar registros.", file=sys.stderr)
                return 3

            fan_count = ec.read_reg(REG_FAN_COUNT)
            mode = ec.read_reg(REG_FAN_MODE)
            print(f"[EC 0xDD] fan_count (0x30) = {fan_count} | mode (0x31) = {mode} ({'Manual' if mode else 'Auto'})")

            if fan_count < 1 or fan_count > 4:
                print(f"Cantidad de ventiladores inesperada ({fan_count}); abortando.", file=sys.stderr)
                return 4

            # Leer estado de cada ventilador (seleccionando índice primero, igual que ZenCool.cs)
            for i in range(fan_count):
                ec.select_fan(i)
                hi, err_hi = ec.try_read_reg(REG_RPM_HI)
                lo, err_lo = ec.try_read_reg(REG_RPM_LO)
                duty, err_duty = ec.try_read_reg(REG_PWM_DUTY)
                rpm_str = (
                    f"{(hi << 8) | lo} RPM (hi=0x{hi:02X}, lo=0x{lo:02X})"
                    if hi is not None and lo is not None
                    else f"N/A (hi={err_hi}, lo={err_lo})"
                )
                duty_str = (
                    f"{duty}/255 ({round(duty * 100 / 255)}%)"
                    if duty is not None
                    else f"N/A ({err_duty})"
                )
                print(f"[EC fan {i}] RPM = {rpm_str} | duty (0x35) = {duty_str}")

            if not args.test_write:
                print("\nLectura completa. Para probar control manual + 0% + vuelta a Auto, ejecutá con --test-write.")
                return 0

            print("\n=== INICIANDO PRUEBA CONTROLADA DE ESCRITURA ===")
            try:
                print("1) Fijando Manual 65% (duty=166) durante 5 segundos...")
                ec.set_manual_duty(fan_count, 166)
                for sec in range(1, 6):
                    time.sleep(1.0)
                    hw_r, hw_t = read_hwmon_info()
                    m_cur, _ = ec.try_read_reg(REG_FAN_MODE)
                    d_cur, _ = ec.try_read_reg(REG_PWM_DUTY)
                    print(f"   t+{sec}s: hwmon={hw_r} RPM | CPU={hw_t} °C | EC mode={m_cur}, duty={d_cur}")

                print("2) Fijando Manual 0% (duty=0) durante 5 segundos...")
                ec.set_manual_duty(fan_count, 0)
                for sec in range(1, 6):
                    time.sleep(1.0)
                    hw_r, hw_t = read_hwmon_info()
                    m_cur, _ = ec.try_read_reg(REG_FAN_MODE)
                    d_cur, _ = ec.try_read_reg(REG_PWM_DUTY)
                    print(f"   t+{sec}s: hwmon={hw_r} RPM | CPU={hw_t} °C | EC mode={m_cur}, duty={d_cur}")
            finally:
                print("3) Restaurando modo Automático (BIOS/EC, reg 0x31 = 0)...")
                ec.set_auto()
                time.sleep(2.0)
                m_after, _ = ec.try_read_reg(REG_FAN_MODE)
                hw_r, _ = read_hwmon_info()
                print(f"   Estado final: mode (0x31) = {m_after} | hwmon = {hw_r} RPM")
    except Exception as e:
        print(f"Error durante el diagnóstico EC: {e}", file=sys.stderr)
        return 5

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
