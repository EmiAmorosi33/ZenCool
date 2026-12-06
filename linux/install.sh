#!/usr/bin/env bash
set -euo pipefail

if [[ "${EUID}" -ne 0 ]]; then
  echo "Error: ejecutá este instalador con sudo:"
  echo "  sudo bash \"$0\""
  exit 1
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
INSTALL_DIR="/usr/local/lib/zencool"
BIN_PATH="/usr/local/bin/zencool"
SERVICE_PATH="/etc/systemd/system/zencool.service"
USER_SERVICE_PATH="/etc/systemd/user/zencool-tray.service"
DESKTOP_PATH="/usr/share/applications/zencool.desktop"
AUTOSTART_PATH="/etc/xdg/autostart/zencool.desktop"
ICON_PATH="/usr/share/icons/hicolor/scalable/apps/zencool.svg"

echo "=== Instalando ZenCool para Linux ==="

install -d -m 0755 "${INSTALL_DIR}"
install -m 0644 "${SCRIPT_DIR}/zencool_common.py" "${INSTALL_DIR}/zencool_common.py"
install -m 0644 "${SCRIPT_DIR}/zencool_ec.py" "${INSTALL_DIR}/zencool_ec.py"
install -m 0755 "${SCRIPT_DIR}/zencool_daemon.py" "${INSTALL_DIR}/zencool_daemon.py"
install -m 0644 "${SCRIPT_DIR}/zencool_tray.py" "${INSTALL_DIR}/zencool_tray.py"
install -m 0755 "${SCRIPT_DIR}/zencool_ui.py" "${INSTALL_DIR}/zencool_ui.py"

cat > "${BIN_PATH}" <<'EOF'
#!/usr/bin/env bash
exec /usr/bin/python3 /usr/local/lib/zencool/zencool_ui.py "$@"
EOF
chmod 0755 "${BIN_PATH}"

install -d -m 0755 "$(dirname "${ICON_PATH}")"
install -m 0644 "${SCRIPT_DIR}/zencool.svg" "${ICON_PATH}"
install -m 0644 "${SCRIPT_DIR}/zencool.desktop" "${DESKTOP_PATH}"

# Inicio automático en bandeja al iniciar sesión
install -d -m 0755 "$(dirname "${AUTOSTART_PATH}")"
sed 's|^Exec=/usr/local/bin/zencool$|Exec=/usr/local/bin/zencool --background|' \
  "${SCRIPT_DIR}/zencool.desktop" > "${AUTOSTART_PATH}"
chmod 0644 "${AUTOSTART_PATH}"

install -m 0644 "${SCRIPT_DIR}/zencool.service" "${SERVICE_PATH}"
install -d -m 0755 "$(dirname "${USER_SERVICE_PATH}")"
install -m 0644 "${SCRIPT_DIR}/zencool-tray.service" "${USER_SERVICE_PATH}"

if command -v gtk-update-icon-cache >/dev/null 2>&1; then
  gtk-update-icon-cache -q -f /usr/share/icons/hicolor || true
fi
if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database -q /usr/share/applications || true
fi

systemctl daemon-reload
systemctl enable --now zencool.service
systemctl --global enable zencool-tray.service || true

echo ""
echo "=== Verificando servicio zencool.service ==="
systemctl --no-pager --lines=5 status zencool.service || true

echo ""
echo "Listo. Podés abrir ZenCool desde el menú de aplicaciones o ejecutando:"
echo "  zencool &"
