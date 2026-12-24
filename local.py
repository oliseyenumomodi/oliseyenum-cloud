"""Start the alpha from a dedicated, owner-only installation directory."""

import fcntl
import os
import socket
import sys
from pathlib import Path


def main():
    os.umask(0o077)
    home = Path.home() / ".local/share/oliseyenum-cloud"
    for name in ("data", "run", "shared", "vault"):
        path = home / name
        if (
            path.is_symlink()
            or path.stat().st_uid != os.getuid()
            or path.stat().st_mode & 0o077
        ):
            sys.exit("Expected private local installation directories")
    marker = home / "data" / "storage-root"
    chosen = Path(marker.read_text()) if marker.exists() else home / "shared"
    if marker.exists() and (not chosen.is_absolute() or chosen.name != "Oliseyenum Cloud" or chosen.resolve() != chosen):
        sys.exit("Invalid dedicated storage location")
    if chosen.is_symlink() or not chosen.is_dir() or chosen.stat().st_uid != os.getuid() or chosen.stat().st_mode & 0o077:
        sys.exit("Dedicated storage is unavailable or not private")
    os.environ.update(
        OC_LOCAL="1",
        OC_STATE=str(home / "data"),
        OC_RUN=str(home / "run"),
        OC_STORAGE=str(chosen),
        OC_ADMIN="9101",
        OC_FILES="9103",
        OC_PUBLIC="9102",
        OC_METRICS="9104",
        OC_CONNECTOR=str(home / "data"),
        OC_STATUS=str(home / "run"),
    )
    import config as c
    import store

    if sys.argv[1:] == ["code"]:
        if not sys.stdout.isatty():
            sys.exit("Use a private terminal")
        store.init()
        if not store.rows("select id from admins"):
            print("One-time setup code (15 minutes)\n" + store.bootstrap_token())
        else:
            print("Administrator already configured.")
        return
    if sys.argv[1:] == ["launch-url"]:
        store.init()
        print(c.origin + ("/#setup=" + store.bootstrap_token() if not store.rows("select id from admins") else "/"))
        return
    if sys.argv[1:] == ["reset"]:
        import getpass

        if not sys.stdin.isatty():
            sys.exit("Use a private terminal")
        p = getpass.getpass("New passphrase: ")
        if p != getpass.getpass("Repeat: "):
            sys.exit("Mismatch")
        store.change(p)
        return
    with (c.run / "server.lock").open("a") as f:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if sys.argv[1:] == ["provision"]:
            import provision

            with socket.socket() as s:
                s.bind(("127.0.0.1", c.files))
            provision.seed(home / "vault", c.state / "vault.key")
            return
        if sys.argv[1:] != ["serve"]:
            sys.exit("Use serve, code, or reset")
        import uvicorn

        import app
        import local_runtime

        with socket.socket() as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind((c.admin_host, c.admin))
            c.atomic(c.run / "pid", str(os.getpid()))
            try:
                local_runtime.command("files", "start")
                uvicorn.Server(
                    uvicorn.Config(
                        app.app,
                        proxy_headers=False,
                        access_log=False,
                        ws="none",
                        limit_concurrency=40,
                        log_level="warning",
                    )
                ).run(sockets=[s])
            finally:
                import control

                control.offline("eco")
                (c.run / "pid").unlink(missing_ok=True)


if __name__ == "__main__":
    main()
