# Test evidence and release boundaries

Release: **0.4.4-alpha** (desktop build v4.4; final documentation/visual polish), 24 December 2026.

## Verification performed locally

| Area | Evidence |
| --- | --- |
| Desktop installation | Clean extraction/installation of the earlier alpha on Linux Mint 22.3, amd64, CPython 3.12. Selected storage, launch proof and upload/download verified. Current v4.3 package preflight from a new extraction passed. |
| Scoped storage | Real isolated SFTPGo 2.8.0; regular files/subfolders, scoped download, protected and unprotected browse, selection ZIP, preview, upload-only/read-write, expiry, revocation and traversal denial. |
| Admin and registered accounts | Disposable account creation, plain 8+ character password, folder picker, permissions, upload quarantine and approval, no overwrite, quota reservations, revocation and lease checks. |
| Friendly names | Public and protected aliases tested; explicit confirmation for readable unprotected names; rename preserves protection, explicit password removal, old-name invalidation, expiry and native use limits preserved. |
| Browser | Real Chromium desktop/mobile checks across the file manager, admin pages, registered-user sign-in over isolated HTTPS, public folder browser, selected ZIP and upload forms. |
| Cloudflare | Real owner-account OAuth consent and zone preview verified; domain publisher approved; client public; one live direct download reported by the owner. Current named-tunnel status hot-update verified without interrupting the active window. |
| Package | The v4.4 source package was byte-verified and the selected release source audited for private data and runtime state. |

Latest complete core regression before visual polish: **52 passed; three browser tests skipped in that core invocation and executed separately with actual Chromium, all passing (55 distinct tests)**. One third-party TestClient deprecation warning. The final UI status change passed its focused Chromium check. All synthetic screenshots were captured from the actual application.

## Run the tests

From the extracted source directory, install the pinned runtime and test dependencies in a fresh Python 3.12 virtual environment:

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install --only-binary=:all: --require-hashes -r requirements.txt
python -m pip install -r dev.txt
python -m pip check
python -m pytest -q
```

Use a verified native SFTPGo binary and resource files for integration tests. Browser tests are opt-in through `OC_PLAYWRIGHT_MODULE` (a Node Playwright module) and `OC_CHROME` (the Chromium/Chrome executable, default /usr/bin/google-chrome). The GitHub Actions workflow defines the pinned, checksum-verified Linux test lane. The screenshot harness similarly uses the optional browser toolchain and only disposable data.

## Not yet verified

- Production deployment and independent penetration testing.
- External sign-in by an independent registered-user account, multi-device public transfer under real network conditions, edge cache policy and carrier/NAT diversity.
- Full clean-OS install, reboot, upgrade, uninstall and recovery matrix across distributions; Windows, macOS, ARM or alternative Python versions.
- Independent hardware/OS process isolation: the desktop architecture assumes a trusted single local OS account.

Do not treat this alpha as a substitute for a security-audited production file-sharing service. Keep real confidential files out of public alpha tests.

- Release dependency screening (24 December 2026): the public OSV API returned no advisories for the 23 pinned Python package/version pairs. This is a point-in-time database check, not a code or native dependency security audit.

## Exact public-release tree

Final isolated regression on the staged public source, including real Chromium browser workflows: **55 passed, 0 failed, 0 skipped** (one third-party TestClient deprecation warning). The 23 pinned Python package versions were checked against the public OSV advisory database; no advisory was returned. The earlier private GitHub Actions run was not started because GitHub reported an account billing restriction. No hosted CI success is claimed from that run; local tests ran successfully. The workflow can also be dispatched manually.
