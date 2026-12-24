# User guide

**Oliseyenum Cloud · Your machine. Your files. Your cloud.**

A self-hosted file-sharing and workspace application from [Oliseyenum Studio](https://oliseyenum.tech). Contact: [support@oliseyenum.tech](mailto:support@oliseyenum.tech).

This guide covers the per-user Linux desktop alpha. Start with sample files in a trusted test account or disposable virtual machine. Windows, macOS, mobile installers and production-grade multi-tenant hosting are not supported or certified by this release. Recipients can use a modern web browser, including on a phone.

## 1. Understand the two ways to use Cloud

| Role | Where you work | What you can do |
|---|---|---|
| Administrator | The private desktop console | Create folders, manage files and user access, approve uploads, manage shares and start or stop internet access |
| Recipient | A shared folder URL in your browser | Browse and download the selected folder, or upload if the administrator allowed it |
| Registered workspace user | The invitation's `/account` sign-in page | Work in your assigned folder, within your administrator's permissions |

Only the desktop administrator installs Oliseyenum Cloud. Recipients and registered users do **not** install anything or create a Cloudflare account.

## 2. Install on a Linux desktop

### Prerequisites

The desktop installer targets Debian-family x86_64 Linux (Ubuntu, Debian or Linux Mint) with the following dependencies. Testing has been performed on Linux Mint with Python 3.12; the complete distribution/version matrix remains unverified.

- Python 3.12 and its `venv` and `ensurepip` support.
- The complete [SFTPGo 2.8.0 Linux package](https://github.com/drakkan/sftpgo/releases), including templates and static files, with the executable at `/usr/bin/sftpgo`.
- [cloudflared 2026.12.0](https://developers.cloudflare.com/tunnel/downloads/), with the executable at `/usr/local/bin/cloudflared`.
- Bash, curl, the standard Linux utility tools and `xdg-utils`.
- Optional: Zenity for the native storage folder picker, and vnStat for network totals.

Use verified official packages and your distribution's package manager to install missing prerequisites. Third-party programs are not bundled and may require administrator permission to install. The Cloud installer itself runs as your ordinary desktop user; do not run it with sudo. It uses a separate private installation and must not replace an existing file server.

1. From the project's GitHub repository, download the source ZIP for the release you want.
2. Extract the ZIP into a trusted local folder. Open that extracted folder in your file manager.
3. Right-click an empty part of the folder and choose **Open in Terminal**, or navigate to it from a terminal.
4. Run the no-change preflight:

   ```bash
   bash install-local.sh --check
   ```

   If the preflight reports a missing dependency, install that dependency using the official instructions and run the check again.

5. When the preflight passes, run the installer:

   ```bash
   bash install-local.sh
   ```

   It installs hash-locked Python dependencies in a private virtual environment, prepares file storage, creates a desktop launcher and, by default, a desktop-login startup entry. Internet access is needed for dependency installation. Existing installations and occupied ports are refused rather than overwritten.

6. Open **OLISEYENUM CLOUD Alpha** from the desktop applications menu. If it is already open, use the displayed setup page.

After installation, normal setup and daily use happen in the browser interface. There is no need to keep a terminal open.

## 3. First-time setup

The local console normally opens at `http://127.0.0.3:9101/`. This address is private to the computer running the application. Never put it behind an internet tunnel.

1. Open the desktop application so it can generate a short-lived one-time setup proof automatically.
2. Create your administrator passphrase and confirm it. Use at least eight characters; ordinary words and digits are allowed. Avoid common, repeated or easily guessed passwords. A long, unique passphrase is safer.
3. Choose the server's friendly name and the network interface you want to monitor, normally your active Wi-Fi or wired adapter. Choosing an interface does not publish the admin console.
4. Choose a preferred connection type: local only, a temporary link, or a custom domain. This preference does not open internet access.
5. Select a branding display option if offered.
6. Use the default storage folder or **Choose folder** to select a parent directory. Cloud creates a new private **Oliseyenum Cloud** subfolder there. It does not share the whole drive or existing files at that location. If the folder picker is unavailable, use the default location.
7. Create the administrator and check that storage is running and internet access is off.

Use a Linux filesystem that supports private owner permissions. Keep the selected storage available at its original location when starting the app. If you need to move it later, read the [backup and recovery guidance](ADMIN_GUIDE.md#back-up-and-restore) first.

## 4. Start with a local file test

Open **Files**, then:

- Create a test folder, open it and upload a harmless sample file.
- Use the file list to navigate between folders and download the file again.
- Confirm the file contents match your original.

Nothing is published at this stage. You are testing access to your own storage on the same computer.

## 5. Use a shared folder as a recipient

When someone gives you a folder link, open it in your browser. The link identifies only the folder they chose; you cannot browse up to their storage root.

- **Browse & download:** open subfolders, search the current folder, preview supported images or PDFs where available, or download a file. Select files to download a ZIP, or use **Download all** if offered.
- **Browse, download & upload:** also lets you send files into the shared folder.
- **Upload only:** lets you submit files without seeing or downloading the folder contents.

A protected link asks for its share password. If your browser prompts for a Basic Authentication username, enter `guest` and the password supplied by the administrator. The link password is not an administrator or workspace passphrase. A public link opens without a password.

A link may expire, reach its use limit, be revoked, or become unavailable when its owner stops internet sharing. Ask the sender for a new link if needed. Do not forward files or access links without their permission.

Limits for the folder browser: individual file downloads and uploads up to 100 MB; selected ZIPs up to 100 files and 100 MB together; supported image/PDF previews up to 25 MB. The direct full-folder ZIP is handled by SFTPGo and may be constrained by file size, network conditions and provider limits.

## 6. Use a registered workspace

Ask your administrator for the public sign-in URL, username and initial passphrase. An example URL has the form `https://cloud.example.com/account`; use the actual address they provide.

1. Sign in with your **own** username and passphrase.
2. Browse the assigned folder using the file manager. Search, open folders, select files for a ZIP and download individual files if allowed.
3. Select **Upload file** to submit a file. If the administrator requires approval, the file remains private until they inspect and approve it. Direct uploads appear after they finish.
4. If allowed to edit, use **New folder** or **Rename** an ordinary file. Destructive deletion is not available.
5. If allowed to create shares, navigate to the intended folder, choose **Share folder**, and configure an expiry, optional name and optional password. Your link permits read-only browsing/download of that folder, not the entire storage service.
6. Use **Manage links** to edit or revoke links you created. An existing protected link keeps its password on rename unless you explicitly remove or replace the password. A new name may invalidate the old URL.
7. Sign out when you finish, particularly on a shared device.

A link name of 3–48 lowercase letters, digits and hyphens may be chosen; the interface converts spaces to hyphens and normalises case. Leaving the name blank generates a random URL. If you enable a password, use at least eight characters. If you choose an unprotected readable name, explicitly confirm that anyone who knows or guesses it can access the folder while sharing is available. Prefer a password if confidentiality matters. Share that password separately.

Workspace access, upload approvals, quotas and links can be changed by the administrator. Their policy changes revoke your sessions and delegated links. Ask them to review any access problem rather than trying to bypass it.

## Next steps

- [Administrator guide](ADMIN_GUIDE.md): sharing, Cloudflare, users, uploads, operation and backups.
- [Privacy and data handling](PRIVACY.md): what remains local and what is processed by third parties.
- [Troubleshooting](TROUBLESHOOTING.md): common setup and connection problems.
- [Architecture overview](ARCHITECTURE_OVERVIEW.md): component and trust boundaries.
