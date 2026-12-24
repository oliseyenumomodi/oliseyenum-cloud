# Troubleshooting

The desktop edition starts private and intentionally refuses unsafe or conflicting operations. Work through the checks below before changing an existing installation. Never forward the private management/API ports to bypass a failed connection.

## Installation and local setup

| Issue | What to check |
|---|---|
| Preflight reports a missing dependency | Run `bash install-local.sh --check` from the extracted release folder; read the named prerequisite. Install the verified package from its official source, then retry. See [User guide](USER_GUIDE.md#prerequisites). |
| Wrong architecture or Python version | The alpha targets Debian-family x86_64 Linux and Python 3.12. Do not replace system Python blindly or force the script past a rejected check. Other versions/OS combinations are not certified. |
| Existing installation or desktop entry found | The fresh installer refused to overwrite your state. Open the installed application instead. If you want to update, make a complete backup and follow the release's update instructions. Do not delete unrelated installations. |
| Private port already in use | The administrator, share gateway, SFTPGo API and readiness service use specific loopback ports 9101–9104. Identify the conflicting programme using normal local administration. Do not stop an unrelated service or change the exposed connector target. |
| No app menu entry or page opens | Reopen the launcher from your Linux application menu. If necessary, use `~/.local/share/oliseyenum-cloud/cloud open` as the ordinary desktop user; do not run it with sudo. |
| Setup asks for a proof/code | Start from the desktop app menu; the launcher supplies the short-lived bootstrap proof automatically. If it expired, close that setup tab and launch again. |
| Passphrase rejected | Use at least eight characters and avoid common or easily guessed passphrases. There is no compulsory symbol/uppercase composition rule. |
| Folder picker is unavailable | Install Zenity through your distribution's package manager, or use default storage. A selected parent must permit a new private owner-only subdirectory; existing data is never adopted silently. |
| Selected storage missing, moved or inaccessible | Reconnect the original drive and check its path, owner and private permissions. Do not loosen permissions globally. A moved or recreated folder may require manual recovery and reassignment. See [Back up and restore](ADMIN_GUIDE.md#back-up-and-restore). |
| Local files unavailable | Check Services and start local storage. If the console itself will not start, inspect the app-owned local runtime log (below), with secrets removed before reporting. |

The desktop launcher writes its local runtime log under `~/.local/share/oliseyenum-cloud/run/server.log`. Read it locally; do not post it wholesale. Keep runtime logs, databases and private files out of public issues.

## Cloudflare and public access

| Issue | What to check |
|---|---|
| No Cloudflare account or domain | Local storage does not require either. For testing, choose Temporary access. To use a custom hostname, add the domain to your own Cloudflare account first. |
| Connect Cloudflare missing | The one-click public OAuth configuration may be unavailable in this build. Use the manual scoped API token option in Tunnels. Never use a global key. |
| Authorisation expires or zones cannot be listed | Ensure you are signed into the local admin console and the correct Cloudflare account. Re-authorise management; the grant is deliberately short-lived. Confirm the necessary scopes and resource permissions. |
| Callback did not finish | Keep the local console running, use the original authorisation attempt from its browser context, and retry after cancelling a stale attempt. The loopback callback is local to the host at 127.0.0.3:9101. Do not publish it. |
| Custom domain shows configured but not connected | Your DNS/tunnel can be saved while the public window is closed. Start sharing using the Custom domain connection. You do not need to re-authorise management just to start an already-provisioned tunnel. |
| Name/DNS conflict | Choose an unused subdomain, verify the intended Cloudflare zone and preview. Do not overwrite or remove unrelated DNS records. A partial setup may require the app's explicit owned-resource cleanup action. |
| Token appears rejected | Use the intended account/zone, scoped Tunnel Edit, Zone Read and DNS Edit permissions. Ensure the token has not expired or been revoked. Paste it only inside the app. |
| Tunnel fails verification | Verify host internet access, correct DNS, Cloudflare tunnel status and applicable firewall restrictions. The app closes the window if HTTPS does not verify its own gateway. Check the official provider documentation; never disable the verification or expose raw local ports. |
| Bare public hostname gives 404 | Expected. Use the specific folder-share link or the administrator-provided `/account` sign-in URL. |
| Temporary URL changed | Temporary addresses may rotate between runs. Copy the new share link after the verified connection is online. For a stable hostname, provision a custom domain. |
| Internet sharing stops unexpectedly | Check local storage/service health, network loss, sleep, shutdown, duration or budget rules. A 0-minute duration is unlimited only while the host and connection remain healthy. |
| Management authorisation disconnected but sharing still runs | Expected: the short-lived authorisation is separate from the active named connector. Use Stop sharing to end public access. |
| Need to remove the custom domain | Stop sharing, open Manage Cloudflare resources, re-authorise and confirm removal of the owned hostname/tunnel. Do not delete the whole domain or unrelated records. |

Read [Connect the internet](ADMIN_GUIDE.md#connect-the-internet) for the intended connection flow. For provider setup, use the official [Cloudflare Tunnel documentation](https://developers.cloudflare.com/tunnel/).

## Shared folders and accounts

| Issue | What to check |
|---|---|
| Link stopped working | It may have expired, reached its use limit, been revoked, changed name or lost its verified online tunnel. Ask the owner to review Sharing or Manage links. |
| Protected folder prompts for credentials | Use username `guest` with the share password supplied by its owner. Do not use an administrator or registered-user passphrase. |
| Old short name returns 404 after editing | Expected. For native administrator shares, the original random link may still work; revoke the complete share to invalidate it. For user-delegated links, changing the name replaces its previous URL. |
| Friendly name rejected | Use 3–48 lowercase letters, digits and hyphens; choose a name that is not already used. For an unprotected readable name, explicitly confirm its public-access warning. A new optional password needs eight or more characters. |
| Recipient cannot browse or upload | Check the access scope. Upload-only links deliberately do not show files; read-only links do not accept uploads. |
| Workspace login rejected | Confirm the invitation's `/account` address, username, passphrase and active verified tunnel. Ask the administrator whether the account is enabled or policy changed. Do not enter admin credentials in the user portal. |
| Folder assignment unavailable | The administrator must select a specific existing folder that does not overlap another account's assignment. If it changed identity or was moved, re-save the intended assignment after checking the actual folder. |
| Uploaded file missing | A registered user may require approval. The administrator should check Users → Upload review; pending submissions remain invisible to recipients. |
| Approval or upload rejected | Check filename conflicts, quota, available space, policy changes and file size. Existing files are never overwritten. Reject obsolete pending submissions and ask for a new upload after resolving the conflict. |
| ZIP or preview fails | Select individual regular files; selected ZIPs allow up to 100 files and 100 MB total. Native browser downloads/uploads have 100 MB bounds; safe previews are limited to 25 MB. Unsupported formats can be downloaded instead if permitted. Provider/network limits can also interrupt transfer. |
| A symlink, hard-link or mounted path is missing | The gateway deliberately excludes unsafe file types/paths or rejects the operation. Use ordinary regular files in the assigned storage. Do not use links or alternate mounts to bypass folder isolation. |

## Restore, support and reporting

Configuration snapshots do not back up files or credentials. Stop public sharing and local services before making full backups; preserve original data, vault and selected storage safely. See [complete backup and recovery](ADMIN_GUIDE.md#back-up-and-restore).

For ordinary support, contact [support@oliseyenum.tech](mailto:support@oliseyenum.tech) or visit [Oliseyenum Studio](https://oliseyenum.tech). Include:

- Release/tag, Linux distribution, architecture and Python/native dependency versions.
- The operation attempted, exact redacted error, and whether local storage/verified sharing was active.
- Clear steps to reproduce with harmless synthetic files.
- Redacted screenshots if helpful.

Never attach private files, usernames/passwords, session cookies, bootstrap proofs, tokens, connector credentials, private share URLs or databases. For suspected security issues, report privately through the project's security channel rather than publishing details that could expose another installation.

This is an alpha. If a test fails, stop sharing and preserve the failure information instead of weakening privacy or safety protections.
