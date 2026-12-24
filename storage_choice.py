"""First-run native storage selection, never an arbitrary web-supplied path."""
import hmac
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from fastapi import HTTPException
import config as c
import store as db

FOLDER = "Oliseyenum Cloud"


def check_private(path):
    st = path.stat()
    if path.is_symlink() or not path.is_dir() or st.st_uid != os.getuid() or st.st_mode & 0o077:
        raise ValueError("Storage must be a private directory owned by this desktop user")
    return path


def root_for(base):
    marker = base / "data" / "storage-root"
    if marker.is_file():
        raw = marker.read_text()
        p = Path(raw)
        if not p.is_absolute() or p.name != FOLDER or p.resolve() != p:
            raise ValueError("Invalid dedicated storage location")
        return check_private(p)
    return check_private(base / "shared")


def new_root(parent, base):
    if not parent.is_absolute() or any(ord(ch) < 32 for ch in str(parent)):
        raise HTTPException(422, "Choose an ordinary local folder")
    try:
        parent = parent.resolve(strict=True)
        if not parent.is_dir() or parent.stat().st_uid != os.getuid() or parent.is_relative_to(base.resolve()):
            raise ValueError()
        root = parent / FOLDER
        root.mkdir(mode=0o700)  # Never reuse or inspect an existing directory.
        try:
            return check_private(root)
        except Exception:
            root.rmdir()
            raise
    except FileExistsError:
        raise HTTPException(409, "A cloud folder already exists there. Choose a different parent folder.")
    except (ValueError, OSError):
        raise HTTPException(422, "Choose a writable, owner-controlled Linux folder that supports private permissions")


def pick_parent():
    if not Path('/usr/bin/zenity').is_file():
        raise HTTPException(409, "Native folder chooser unavailable. Install Zenity or keep the default storage.")
    try:
        result = subprocess.run(['/usr/bin/zenity', '--file-selection', '--directory', '--title=Choose a parent folder for Oliseyenum Cloud storage'], text=True, capture_output=True, timeout=120, check=False)
    except (OSError, subprocess.TimeoutExpired):
        raise HTTPException(409, "Could not open your desktop folder chooser")
    if result.returncode != 0:
        return None
    return Path(result.stdout.rstrip('\n'))


def change(proof):
    if not c.local:
        raise HTTPException(409, "Storage selection is available in desktop setup")
    with db.authlock():
        hashed, expires = db.get('proof', ['', 0])
        if db.rows('select id from admins') or db.now() >= expires or not hmac.compare_digest(db.digest(proof), hashed):
            raise HTTPException(403, "Open the desktop application to renew first-run setup")
        if any(c.storage.iterdir()):
            raise HTTPException(409, "Storage contains files; changing it requires a separate migration")
        parent = pick_parent()
        if parent is None:
            return {'root': str(c.storage), 'changed': False}
        base = c.state.parent
        target = new_root(parent, base)
        previous = c.storage
        marker = c.state / 'storage-root'
        old_marker = marker.read_text() if marker.exists() else None
        vault = base / 'vault'
        key = c.state / 'vault.key'
        staging = Path(tempfile.mkdtemp(prefix='.setup-storage-', dir=base))
        import local_runtime
        import provision
        moved = False
        try:
            local_runtime.command('files', 'stop')
            vault.rename(staging / 'vault')
            moved = True
            key.rename(staging / 'vault.key')
            vault.mkdir(mode=0o700)
            c.storage = target
            os.environ['OC_STORAGE'] = str(target)
            provision.seed(vault, key)
            local_runtime.command('files', 'start')
            c.atomic(marker, str(target))
        except Exception:
            local_runtime.command('files', 'stop')
            if moved:
                if vault.exists(): shutil.rmtree(vault)
                (staging / 'vault').rename(vault)
                if (staging / 'vault.key').exists(): (staging / 'vault.key').replace(key)
            c.storage = previous
            os.environ['OC_STORAGE'] = str(previous)
            if old_marker is None: marker.unlink(missing_ok=True)
            else: c.atomic(marker, old_marker)
            try: target.rmdir()
            except OSError: pass
            local_runtime.command('files', 'start')
            raise HTTPException(503, 'Could not initialise the selected storage; previous empty root restored')
        finally:
            if not (staging / 'vault').exists() and not (staging / 'vault.key').exists(): staging.rmdir()
        # The staged vault held only newly generated first-run credentials and no user records.
        shutil.rmtree(staging)
        return {'root': str(target), 'changed': True}
