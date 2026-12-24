#!/usr/bin/env bash
# Desktop alpha: entirely per-user; never repurpose operating-system service units.
set -Eeuo pipefail
umask 077
export PATH=/usr/local/bin:/usr/bin:/bin
unset PYTHONPATH PYTHONHOME
cd -- "$(dirname -- "$(realpath -- "$0")")"
source_dir=$PWD
base="$HOME/.local/share/oliseyenum-cloud"
open_app=true; autostart=true; check_only=false
for arg in "$@"; do
 case "$arg" in
  --check) check_only=true;;
  --no-open) open_app=false;;
  --no-autostart) autostart=false;;
  *) echo 'Usage: bash install-local.sh [--check] [--no-open] [--no-autostart]'; exit 2;;
 esac
done
fail(){ printf 'Install stopped: %s\n' "$*" >&2; exit 1; }
(( EUID != 0 )) || fail 'Run as your ordinary desktop user, not root.'
. /etc/os-release
[[ $ID =~ ^(ubuntu|debian|linuxmint)$ && $(uname -m) == x86_64 ]] || fail 'This alpha requires Debian-family x86_64 Linux.'
/usr/bin/python3 -c 'import sys,venv,ensurepip; assert sys.version_info[:2]==(3,12)' || fail 'Install Python 3.12 and python3.12-venv using your distribution package manager.'
[[ -x /usr/bin/sftpgo ]] && [[ $(/usr/bin/sftpgo --version) == 'SFTPGo 2.8.0-'* ]] || fail 'Install SFTPGo 2.8.0 from https://github.com/drakkan/sftpgo/releases (use verified upstream packages).'
[[ -d /usr/share/sftpgo/templates && -d /usr/share/sftpgo/static ]] || fail 'Install the full SFTPGo Linux package, not just its executable.'
[[ -x /usr/local/bin/cloudflared ]] && [[ $(/usr/local/bin/cloudflared --version) == 'cloudflared version 2026.12.0 '* ]] || fail 'Install verified cloudflared 2026.12.0 at /usr/local/bin/cloudflared; see https://developers.cloudflare.com/tunnel/downloads/.'
command -v vnstat >/dev/null || printf 'Optional: install vnstat using your package manager for traffic totals.\n'
command -v zenity >/dev/null || printf 'Optional: install Zenity for native storage selection; default storage is available.\n'
command -v xdg-open >/dev/null || fail 'Install xdg-utils from your distribution.'
[[ -f requirements.txt && -f local.py && -f linux/private.sh ]] || fail 'Extract the complete source ZIP first.'
app_dir="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
auto_dir="${XDG_CONFIG_HOME:-$HOME/.config}/autostart"
menu="$app_dir/oliseyenum-cloud-alpha.desktop"; auto="$auto_dir/oliseyenum-cloud-alpha.desktop"
[[ ! -e "$base" && ! -L "$base" ]] || fail "An installation already exists at $base. Open it from your app menu; no data was changed."
[[ ! -e "$menu" && ! -L "$menu" && ! -e "$auto" && ! -L "$auto" ]] || fail 'Existing desktop entry found; remove or reconcile it before fresh install.'
/usr/bin/python3 - <<'PY'
import socket
from contextlib import ExitStack
with ExitStack() as stack:
    for ip, port in [('127.0.0.3',9101),('127.0.0.2',9102),('127.0.0.1',9103),('127.0.0.2',9104)]:
        s=stack.enter_context(socket.socket()); s.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1); s.bind((ip,port))
print('Private service ports are available.')
PY
"$check_only" && { echo 'Preflight passed. No installation changes made.'; exit 0; }
printf 'Installing Oliseyenum Cloud into your user account. No public access is enabled.\n'
mkdir -p -- "$(dirname "$base")" "$app_dir"
mkdir -m 700 -- "$base"
created_menu=false; created_auto=false
failure(){ echo "Install interrupted. A partial private installation remains at $base; no existing data was overwritten." >&2; "$created_menu" && rm -f -- "$menu" || true; "$created_auto" && rm -f -- "$auto" || true; }
trap failure ERR
for d in app data run shared vault; do mkdir -m 700 "$base/$d"; done
cp -- *.py requirements.txt "$base/app/"
if [[ -f oauth-client.json ]]; then cp -- oauth-client.json "$base/app/"; fi
cp -R -- static assets "$base/app/"
install -m700 linux/private.sh "$base/cloud"
/usr/bin/python3 -m venv "$base/venv"
"$base/venv/bin/python" -m pip --isolated install --disable-pip-version-check --only-binary=:all: --require-hashes -r "$base/app/requirements.txt"
(cd "$base"; venv/bin/python app/local.py provision)
# Quoted XDG Exec paths; escape Desktop Entry metacharacters and percent field codes.
/usr/bin/python3 - "$base" "$menu" "$auto" "$autostart" <<'PY'
import pathlib,sys
base,menu,auto,on=sys.argv[1:]
def quoted(path):
    return '"'+path.replace('\\','\\\\').replace('"','\\"').replace('`','\\`').replace('$','\\$').replace('%','%%')+'"'
def create(path,action):
    p=pathlib.Path(path); p.parent.mkdir(parents=True,exist_ok=True)
    with p.open('x') as f:
        f.write('[Desktop Entry]\nType=Application\nName=OLISEYENUM CLOUD Alpha\nExec='+quoted(base+'/cloud')+' '+action+'\nIcon='+base+'/app/assets/icon.png\nCategories=Network;\nTerminal=false\nX-OC-Owned=alpha-local1\n')
create(menu,'open')
if on=='true': create(auto,'login')
PY
created_menu=true; "$autostart" && created_auto=true || true
"$base/cloud" start
trap - ERR
printf '\nInstalled. Open Oliseyenum Cloud from your desktop application menu to create your administrator.\n'
if "$open_app"; then "$base/cloud" open; fi
