#!/usr/bin/env bash
set -euo pipefail

if [[ "${EUID}" -ne 0 ]]; then
  echo "Error: ejecutá este desinstalador con sudo:"
  echo "  sudo bash \"$0\""
  exit 1
fi

echo "=== Desinstalando ZenCool de Linux ==="

if systemctl is-active --quiet zencool.service 2>/dev/null; then
  systemctl stop zencool.service
fi
if systemctl is-enabled --quiet zencool.service 2>/dev/null; then
  systemctl disable zencool.service
fi
systemctl --global disable zencool-tray.service 2>/dev/null || true

rm -f /etc/systemd/system/zencool.service
rm -f /etc/systemd/user/zencool-tray.service
rm -f /usr/local/bin/zencool
rm -rf /usr/local/lib/zencool
rm -f /usr/share/applications/zencool.desktop
rm -f /etc/xdg/autostart/zencool.desktop
rm -f /usr/share/icons/hicolor/scalable/apps/zencool.svg

systemctl daemon-reload

if command -v gtk-update-icon-cache >/dev/null 2>&1; then
  gtk-update-icon-cache -q -f /usr/share/icons/hicolor || true
fi
if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database -q /usr/share/applications || true
fi

echo "ZenCool desinstalado y ventiladores restaurados a modo Automático (BIOS)."
echo "Nota: si querés borrar también los perfiles guardados, eliminá /etc/zencool."
