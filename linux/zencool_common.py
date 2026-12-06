"""Modelos, serialización de curvas/perfiles y cliente IPC de ZenCool Linux."""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum
import socket
from typing import List, Optional

SOCKET_PATH = "/run/zencool/zencool.sock"
CONFIG_PATH = "/etc/zencool/config.txt"


class FanMode(IntEnum):
    AUTO = 0
    MANUAL = 1
    CURVE = 2


@dataclass(order=True)
class CurvePoint:
    temp: int
    percent: int

    def __post_init__(self) -> None:
        self.temp = max(30, min(100, int(self.temp)))
        self.percent = max(0, min(100, int(self.percent)))


class CurveProfile:
    def __init__(self, name: str, points: Optional[List[CurvePoint]] = None) -> None:
        self.name = self.sanitize_name(name)
        self.points: List[CurvePoint] = list(points) if points else default_curve()
        self.points.sort()

    def clone(self) -> "CurveProfile":
        return CurveProfile(
            self.name,
            [CurvePoint(p.temp, p.percent) for p in self.points],
        )

    @staticmethod
    def sanitize_name(name: str) -> str:
        if not name:
            return "Perfil"
        clean = (
            name.replace("|", "")
            .replace(";", "")
            .replace("=", "")
            .replace("\r", "")
            .replace("\n", "")
            .strip()
        )
        return clean if clean else "Perfil"


def default_curve() -> List[CurvePoint]:
    return [
        CurvePoint(40, 0),
        CurvePoint(55, 30),
        CurvePoint(70, 65),
        CurvePoint(85, 100),
    ]


def max75_curve() -> List[CurvePoint]:
    return [
        CurvePoint(45, 0),
        CurvePoint(55, 22),
        CurvePoint(64, 45),
        CurvePoint(69, 70),
        CurvePoint(73, 92),
        CurvePoint(75, 100),
    ]


def default_profiles(existing_curve: Optional[List[CurvePoint]] = None) -> List[CurveProfile]:
    return [
        CurveProfile("Mi Curva", existing_curve if existing_curve else default_curve()),
        CurveProfile("Máx. 75 °C", max75_curve()),
    ]


def serialize_curve(pts: List[CurvePoint]) -> str:
    ordered = sorted(pts)
    return ",".join(f"{p.temp}:{p.percent}" for p in ordered)


def parse_curve(raw: str) -> List[CurvePoint]:
    pts: List[CurvePoint] = []
    if raw:
        for part in raw.split(","):
            kv = part.split(":")
            if len(kv) == 2:
                try:
                    t = int(kv[0].strip())
                    p = int(kv[1].strip())
                    pts.append(CurvePoint(t, p))
                except ValueError:
                    pass
    if len(pts) < 2:
        return default_curve()
    pts.sort()
    return pts


def serialize_profiles(profiles: List[CurveProfile]) -> str:
    parts = []
    for prof in profiles:
        parts.append(f"{CurveProfile.sanitize_name(prof.name)}={serialize_curve(prof.points)}")
    return ";".join(parts)


def parse_profiles(raw: str) -> List[CurveProfile]:
    result: List[CurveProfile] = []
    if raw:
        for item in raw.split(";"):
            eq = item.find("=")
            if eq > 0:
                name = item[:eq]
                pts_raw = item[eq + 1 :]
                result.append(CurveProfile(name, parse_curve(pts_raw)))
    if not result:
        return default_profiles(None)
    return result


def evaluate_curve(pts: List[CurvePoint], temp: float) -> int:
    if not pts:
        return 0
    if temp <= pts[0].temp:
        return pts[0].percent
    last = len(pts) - 1
    if temp >= pts[last].temp:
        return pts[last].percent

    for i in range(last):
        a = pts[i]
        b = pts[i + 1]
        if a.temp <= temp <= b.temp:
            if b.temp == a.temp:
                return b.percent
            ratio = (temp - a.temp) / (b.temp - a.temp)
            return int(round(a.percent + ratio * (b.percent - a.percent)))
    return pts[last].percent


def send_ipc_command(command: str, timeout: float = 0.8, sock_path: str = SOCKET_PATH) -> str:
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(timeout)
        s.connect(sock_path)
        s.sendall((command + "\n").encode("utf-8"))
        chunks: List[bytes] = []
        while True:
            data = s.recv(4096)
            if not data:
                break
            chunks.append(data)
            if b"\n" in data:
                break
        return b"".join(chunks).decode("utf-8", errors="replace").splitlines()[0] if chunks else ""
