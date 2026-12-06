#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
OUT_FILE="${ROOT_DIR}/dist/ZenCool-Linux-Setup.sh"

FILES=(
  "zencool_common.py"
  "zencool_ec.py"
  "zencool_daemon.py"
  "zencool_tray.py"
  "zencool_ui.py"
  "probe_ec.py"
  "zencool.service"
  "zencool-tray.service"
  "zencool.desktop"
  "zencool.svg"
  "install.sh"
  "uninstall.sh"
)

for f in "${FILES[@]}"; do
  if [[ ! -f "${SCRIPT_DIR}/${f}" ]]; then
    echo "Error: falta el archivo ${SCRIPT_DIR}/${f}" >&2
    exit 1
  fi
done

mkdir -p "${ROOT_DIR}/dist"

cat > "${OUT_FILE}" <<'HEADER'
#!/usr/bin/env bash
# =============================================================================
# ZenCool — Instalador único para Linux (64 bits, notebooks ASUS)
# =============================================================================
# Uso:
#   sudo bash ZenCool-Linux-Setup.sh              # Instalar ZenCool
#   sudo bash ZenCool-Linux-Setup.sh --check      # Solo probar compatibilidad EC
#   sudo bash ZenCool-Linux-Setup.sh --uninstall  # Desinstalar por completo
# =============================================================================
set -euo pipefail

ACTION="install"
case "${1:-}" in
  ""|--install) ACTION="install" ;;
  --uninstall)  ACTION="uninstall" ;;
  --check)      ACTION="check" ;;
  -h|--help)
    echo "ZenCool para Linux — Instalador único"
    echo ""
    echo "Uso:"
    echo "  sudo bash $0              Instala ZenCool y activa el servicio"
    echo "  sudo bash $0 --check      Verifica si tu notebook ASUS es compatible (solo lectura)"
    echo "  sudo bash $0 --uninstall  Desinstala ZenCool y restaura el ventilador a Auto"
    exit 0
    ;;
  *)
    echo "Opción desconocida: $1 (usa --help para ver las opciones)" >&2
    exit 2
    ;;
esac

if [[ "${EUID}" -ne 0 ]]; then
  echo "Este instalador necesita permisos de administrador (root)."
  echo "Ejecutá:"
  echo "  sudo bash \"$0\" ${1:-}"
  exit 1
fi

TMP_DIR="$(mktemp -d /tmp/zencool-setup.XXXXXX)"
cleanup() { rm -rf "${TMP_DIR}"; }
trap cleanup EXIT

PAYLOAD_LINE="$(awk '/^__ZENCOOL_PAYLOAD_BELOW__$/ {print NR + 1; exit 0;}' "$0")"
tail -n +"${PAYLOAD_LINE}" "$0" | base64 -d | tar -xzf - -C "${TMP_DIR}"

if [[ "${ACTION}" == "uninstall" ]]; then
  bash "${TMP_DIR}/uninstall.sh"
  exit 0
fi

# Verificar lockdown / Secure Boot
if [[ -r /sys/kernel/security/lockdown ]]; then
  if ! grep -q '\[none\]' /sys/kernel/security/lockdown; then
    echo "AVISO: El kernel tiene activo 'lockdown' (habitualmente por Secure Boot)."
    echo "ZenCool necesita acceso a /dev/port desde su servicio root para hablar con el EC."
    echo "Desactivá Secure Boot en la BIOS/UEFI y volvé a ejecutar este instalador."
    exit 1
  fi
fi

if [[ "${ACTION}" == "check" ]]; then
  python3 "${TMP_DIR}/probe_ec.py"
  exit $?
fi

# Verificar dependencias de Python/GTK4/Libadwaita/Cairo
check_python_deps() {
  python3 -c "
import cairo, gi
gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
from gi.repository import Gtk, Adw, Gio
" >/dev/null 2>&1
}

if ! command -v python3 >/dev/null 2>&1 || ! check_python_deps; then
  echo "Faltan dependencias gráficas de Python (GTK4, Libadwaita o PyCairo)."
  echo ""
  if command -v pacman >/dev/null 2>&1; then
    echo "En Arch / CachyOS / Manjaro instalalas con:"
    echo "  sudo pacman -S python python-gobject python-cairo gtk4 libadwaita"
  elif command -v apt-get >/dev/null 2>&1; then
    echo "En Ubuntu / Debian / Mint instalalas con:"
    echo "  sudo apt update && sudo apt install -y python3 python3-gi python3-gi-cairo gir1.2-gtk-4.0 gir1.2-adw-1"
  elif command -v dnf >/dev/null 2>&1; then
    echo "En Fedora instalalas con:"
    echo "  sudo dnf install -y python3 python3-gobject python3-cairo gtk4 libadwaita"
  elif command -v zypper >/dev/null 2>&1; then
    echo "En openSUSE instalalas con:"
    echo "  sudo zypper install -y python3 python3-gobject python3-gobject-Gdk python3-pycairo typelib-1_0-Gtk-4_0 typelib-1_0-Adw-1"
  else
    echo "Instalá los paquetes de Python 3, PyGObject, PyCairo, GTK4 y Libadwaita de tu distribución."
  fi
  echo ""
  echo "Después volvé a ejecutar: sudo bash \"$0\""
  exit 1
fi

echo "=== Verificando compatibilidad con el controlador de ventiladores (EC) ==="
if ! python3 "${TMP_DIR}/probe_ec.py" >/dev/null; then
  echo ""
  echo "No se detectó una notebook ASUS compatible en los puertos EC 0x25C/0x25D."
  echo "Podés ver el diagnóstico detallado ejecutando: sudo bash \"$0\" --check"
  exit 1
fi
echo "Hardware ASUS compatible detectado."
echo ""

bash "${TMP_DIR}/install.sh"

# Si se ejecutó desde una sesión gráfica con sudo, lanzar ZenCool para ese usuario
if [[ -n "${SUDO_USER:-}" && "${SUDO_USER}" != "root" ]]; then
  USER_UID="$(id -u "${SUDO_USER}")"
  if [[ -d "/run/user/${USER_UID}" ]]; then
    echo ""
    echo "Iniciando ZenCool en tu sesión gráfica..."
    su - "${SUDO_USER}" -c "XDG_RUNTIME_DIR=/run/user/${USER_UID} DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/${USER_UID}/bus nohup /usr/local/bin/zencool >/dev/null 2>&1 &" || true
  fi
fi

exit 0
__ZENCOOL_PAYLOAD_BELOW__
HEADER

tar -czf - -C "${SCRIPT_DIR}" "${FILES[@]}" | base64 >> "${OUT_FILE}"
chmod 0755 "${OUT_FILE}"

echo "Generado: ${OUT_FILE} ($(du -h "${OUT_FILE}" | cut -f1))"
