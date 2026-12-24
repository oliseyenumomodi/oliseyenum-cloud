"""Explicit isolated smoke test. Run with python -m tests.browser."""

import os
import socket
import subprocess
import tempfile
import threading
import time
from contextlib import ExitStack

import uvicorn
from playwright.sync_api import sync_playwright


def main():
    with (
        tempfile.TemporaryDirectory() as d,
        socket.socket() as sock,
        ExitStack() as cleanup,
    ):
        sock.bind(("127.0.0.1", 0))
        with socket.socket() as tmp:
            tmp.bind(("127.0.0.1", 0))
            port = tmp.getsockname()[1]
        os.environ.update(
            OC_STATE=d,
            OC_RUN=d,
            OC_ADMIN=str(sock.getsockname()[1]),
            OC_FILES=str(port),
            OC_STORAGE=d + "/shared",
        )
        import app
        import config
        import provision
        import store

        config.storage.mkdir()
        provision.seed(config.state, config.state / "vault.key")
        proc = subprocess.Popen(
            ["sftpgo", "serve", "-c", d, "-l", ""],
            cwd=d,
            env={"HOME": d},
            stdout=subprocess.DEVNULL,
        )
        cleanup.callback(proc.wait, 15)
        cleanup.callback(proc.terminate)

        # Do not query host daemons while testing UI.
        app.ctl.services = lambda: {
            k: {"running": "unknown", "boot": "unknown", "memory": None}
            for k in ("files", "gateway", "tunnel")
        }
        app.ctl.ready = lambda url: False
        app.ctl.run = lambda args: (_ for _ in ()).throw(OSError())
        store.init()
        proof = store.bootstrap_token()
        server = uvicorn.Server(
            uvicorn.Config(
                app.app, access_log=False, log_level="warning", proxy_headers=False
            )
        )
        t = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        t.start()
        for _ in range(100):
            if server.started:
                break
            time.sleep(0.05)
        with sync_playwright() as p:
            b = p.chromium.launch(
                executable_path="/usr/bin/google-chrome",
                args=["--disable-background-networking"],
            )
            page = b.new_page(viewport={"width": 1280, "height": 950})
            page.set_default_timeout(6000)
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(config.origin)

            def button(label):
                return page.get_by_role("button", name=label, exact=True)

            def fill(name, v):
                return page.locator('[name="' + name + '"]').fill(v)

            pw = store.nonce()
            fill("proof", proof)
            fill("password", pw)
            fill("name", "Studio server")
            button("Create administrator").click()
            try:
                page.get_by_text("Private access", exact=True).wait_for()
            except Exception:
                print(page.locator("#notice").inner_text(), errors)
                raise
            if os.getenv("SCREENSHOT"):
                page.screenshot(path=os.environ["SCREENSHOT"])
            button("Start sharing").focus()
            assert page.locator("#hint").is_visible()
            button("Start sharing").click()
            page.get_by_role("heading",name="Tunnels",exact=True).wait_for()
            page.get_by_text("Backups", exact=True).first.click()
            button("Create snapshot").click()
            button("Restore").wait_for()
            page.locator("nav").get_by_text("Files", exact=True).click()
            button("New folder").click()
            fill("folder", "Research")
            button("Create folder").click()
            button("Open").click()
            page.get_by_role("heading", name="/Research").wait_for()
            button("Upload files").click()
            page.locator("[type=file]").set_input_files(
                {
                    "name": "notes.txt",
                    "mimeType": "text/plain",
                    "buffer": b"synthetic data",
                }
            )
            button("Upload").click()
            page.get_by_text("Download", exact=True).wait_for()
            if os.getenv("FILE_SCREENSHOT"):
                page.screenshot(path=os.environ["FILE_SCREENSHOT"])
            with page.expect_download() as download:
                page.get_by_text("Download", exact=True).click()
            assert download.value.path().read_bytes() == b"synthetic data"
            button("Share folder").click()
            button("Create share").click()
            button("Confirm").click()
            button("Revoke").click()
            button("Confirm").click()
            page.get_by_text("No shares yet.").wait_for()
            button("Theme").click()
            page.set_viewport_size({"width": 390, "height": 844})
            for tab in [
                "Services",
                "Network",
                "Settings",
                "Logs",
                "Tunnels",
                "Overview",
            ]:
                page.locator("nav").get_by_text(tab, exact=True).click()
                page.get_by_role("heading", name=tab, exact=True).wait_for()
                page.get_by_text("Loading…", exact=True).wait_for(state="hidden")
                assert page.evaluate(
                    "document.documentElement.scrollWidth<=innerWidth"
                ), tab
            page.locator("nav").get_by_text("Backups", exact=True).click()
            button("Restore").wait_for()
            if os.getenv("MOBILE_SCREENSHOT"):
                page.screenshot(path=os.environ["MOBILE_SCREENSHOT"])
            button("Sign out").click()
            fill("password", pw)
            button("Sign in").click()
            button("Restore").wait_for()
            page.locator("nav").get_by_text("Overview", exact=True).click()
            page.get_by_text("Private access", exact=True).wait_for()
            assert not errors, errors
            print("Chrome", b.version, "smoke passed")
            b.close()
        server.should_exit = True
        t.join(5)


if __name__ == "__main__":
    main()
