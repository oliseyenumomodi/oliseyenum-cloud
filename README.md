<div align="center">
  <img src="assets/logo.webp" width="104" alt="Oliseyenum Cloud logo">
  <h1>Oliseyenum Cloud</h1>
  <p><strong>Your machine. Your files. Your cloud.</strong></p>
  <p>A self-hosted, local-first file manager for Linux, with controlled sharing, managed user workspaces and optional Cloudflare access.</p>
  <p><strong>Linux x86_64</strong> · <strong>Python 3.12</strong> · <strong>Desktop alpha</strong> · <strong>MIT-licensed code</strong></p>
</div>

## What is Oliseyenum Cloud?

Keep your files on your own computer and choose exactly what others can access. Oliseyenum Cloud combines a local storage console, a separate recipient file browser and a guided Cloudflare connection. It is built by [Oliseyenum Studio](https://oliseyenum.tech).

**This is an experimental Linux desktop release, not a production-hardened cloud service.** Use a dedicated trusted account or test machine and synthetic or non-sensitive files first. You manage the host, backups, domain, network and availability.

## What you can do

| Feature | How it works |
| --- | --- |
| Local storage | Choose a dedicated storage folder, create folders, upload and download files through the local administrator console. |
| Folder sharing | Create a link to a specific folder; browse, preview supported files, download individually, select files for ZIP, or share an upload-only link. The storage root is not shareable. |
| Friendly links | Choose a memorable, editable name; use an optional password, expiry and usage limit. Guessable public names require explicit confirmation. |
| User workspaces | Create accounts with a specific folder, permissions, storage quota and optional upload approval. Users sign in to the separate public workspace, not the administrator console. |
| Cloudflare | Connect your own account with OAuth, choose your own domain and provision a custom subdomain. Manual scoped token and temporary tunnel options are available. |
| Access control | Start and stop public sharing explicitly, choose timed or unlimited operation, monitor service status, and stop all storage access in an emergency. |

## See it in action

The screenshots in this repository were captured from the running application using fictional files and accounts. They do not show a real public server or real user data.

### Administrator file manager

![Local administrator file manager with fictional folders and files](docs/screenshots/admin-files-desktop.png)

### Managed user workspace

![Registered user workspace showing scoped file access, selection and upload actions](docs/screenshots/workspace-desktop.png)

### Administrator overview and public folder

| Local console | Shared files |
| --- | --- |
| ![Administrator overview with illustrative resource status](docs/screenshots/admin-overview-desktop.png) | ![Public folder browser with selected files](docs/screenshots/shared-folder-desktop.png) |

[See the complete desktop and mobile screenshot gallery](docs/SCREENSHOTS.md).

## Quick start

### 1. Prepare a supported Linux computer

The alpha installer targets Debian-family **x86_64 Linux** with CPython 3.12 and venv. Linux Mint 22.3 was used during local testing. Install verified native prerequisites first:

- Python 3.12 and its venv package; xdg-utils
- [SFTPGo 2.8.0](https://github.com/drakkan/sftpgo/releases/tag/v2.8.0), full Linux package
- [cloudflared](https://developers.cloudflare.com/tunnel/downloads/) 2026.12.0 at /usr/local/bin/cloudflared
- Zenity (optional native storage folder picker) and vnStat (optional network totals)

See the [administrator guide](docs/ADMIN_GUIDE.md) for detailed instructions. Windows, macOS, other Python versions and ARM are not supported by this alpha installer.

### 2. Download and install

Download the source ZIP from the [alpha release](https://github.com/oliseyenumomodi/oliseyenum-cloud/releases/tag/v0.4.4-alpha), extract it into a folder, and open a terminal in that folder. Run these commands as your ordinary desktop user, **not root**:

```bash
bash install-local.sh --check
bash install-local.sh
```

The no-change preflight checks prerequisites, the existing installation and required ports. The installer creates an isolated per-user application and installs hash-locked Python dependencies. It will not overwrite an existing installation or expose your files by default.

### 3. Open the application and set up storage

Open **Oliseyenum Cloud** from the Linux application menu. The launcher creates the first-run proof automatically. Choose your administrator passphrase, server name, network interface and a dedicated storage location. Start with a sample folder and test a local upload and download.

The administrator console runs on `http://127.0.0.3:9101` and is not routed through the public gateway.

### 4. Connect Cloudflare (optional)

In **Tunnels**, choose Custom domain and **Connect Cloudflare**. Authorise your own account, select a domain already in your Cloudflare account and choose an unused subdomain. Review and confirm the DNS and tunnel creation. The provider's management authorisation is temporary; a successfully provisioned tunnel remains configured until removed. Manual scoped token setup is also supported.

Public sharing is off until you explicitly start it. Once a verified tunnel is active, copy a folder-specific share link or the user sign-in URL at `https://your-subdomain.example/account`. The public hostname by itself intentionally does not expose the administrator or stored files.

### 5. Share safely

Create a dedicated folder containing only the intended files. Choose the minimum permissions needed, a suitable expiry and a password when appropriate. A memorable unprotected link can be guessed. Revoke links when finished, and stop public sharing when it is no longer needed.

## Documentation

- [Administrator and installation guide](docs/ADMIN_GUIDE.md)
- [User and recipient guide](docs/USER_GUIDE.md)
- [Troubleshooting](docs/TROUBLESHOOTING.md)
- [Privacy and data handling](docs/PRIVACY.md)
- [Architecture overview](docs/ARCHITECTURE_OVERVIEW.md)
- [Security reporting](SECURITY.md)
- [Tests and verification](docs/TESTS.md)
- [Third-party components](THIRD_PARTY_NOTICES.md)
- [Contributing](CONTRIBUTING.md) · [Changelog](CHANGELOG.md)

## Development

Run tests in an isolated CPython 3.12 environment on Linux. Native storage tests require SFTPGo; browser checks also require Node, Playwright and Chromium. Tests run using disposable data and do not activate live Cloudflare infrastructure.

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install --only-binary=:all: --require-hashes -r requirements.txt
python -m pip install -r dev.txt
python -m pytest -q
```

Current verification and limitations are recorded in [docs/TESTS.md](docs/TESTS.md). Browser tests use an optional `OC_PLAYWRIGHT_MODULE` path. Do not run tests against an existing installation or real user data.

## Project and contact

**Oliseyenum Cloud** is a project of **Oliseyenum Studio**, by Oliseyenum Omodi.

- Studio: [oliseyenum.tech](https://oliseyenum.tech)
- Contact: [support@oliseyenum.tech](mailto:support@oliseyenum.tech)
- GitHub: [Issues](https://github.com/oliseyenumomodi/oliseyenum-cloud/issues) for ordinary bugs and feature requests
- For security concerns, follow [SECURITY.md](SECURITY.md) rather than posting sensitive details publicly.

Source code is released under the [MIT Licence](LICENSE). The Oliseyenum Cloud name and supplied logos are project branding; see [BRANDING.md](BRANDING.md). Third-party components retain their own licences.
