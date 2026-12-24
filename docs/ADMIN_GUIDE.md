# Administrator guide

**Oliseyenum Cloud · Linux desktop alpha**

This is a per-user, self-hosted application, not a managed storage service. Your computer and selected storage are the source of the files. You are responsible for choosing what to make accessible, maintaining your operating system, protecting credentials, backing up data and controlling third-party connections.

Start with synthetic files on a trusted single-user Linux account or disposable VM. The desktop and historical, unsupported system-wide editions have different trust boundaries; registered users and friendly links are desktop-only features. Follow the [user guide](USER_GUIDE.md) installation steps for the desktop edition.

## Your dashboard

| Area | Purpose |
|---|---|
| Overview | Private/online status, storage and resource summaries |
| Files | Create folders, upload and download, search and navigate the dedicated storage |
| Sharing | Create a share for one chosen folder, configure protection and revoke access |
| Users | Register folder-scoped users, approve pending uploads and view activity |
| Tunnels | Start/stop internet sharing, connect a Cloudflare domain and manage owned resources |
| Network | Selected interface totals and an optional warn or automatically-go-private data budget |
| Services | Check storage/service health, start or stop storage and use Emergency stop |
| Analytics and Logs | Local activity, transfer counters, resource history and audit results |
| Security | Change the administrator passphrase |
| Backups | Save/restore configuration snapshots (not file or credential backups) |
| Settings | Server name, interface, preferred connection, branding and default tunnel duration |

The administrator console remains local at `http://127.0.0.3:9101/`. Do not forward the console or raw SFTPGo management/API ports through a router or a tunnel.

## Create a folder share

1. In **Files**, create/open a folder intended for sharing.
2. Choose **Share folder**, or open **Sharing** and select the intended folder using the folder picker.
3. Choose the least permissive access scope:

   | Access | Recipient abilities |
   |---|---|
   | Browse & download | Browse that folder, preview supported images/PDFs, download individual and selected files or the full native ZIP |
   | Browse, download & upload | The same, plus upload at the shared folder's root |
   | Upload only | Submit files to that folder without directory listing or download |

4. Set the expiry in minutes. A value of 0 creates a non-expiring share until you revoke it; this does not keep the computer or tunnel online. Use the use-limit option if you need a bounded share; 0 means no use limit. Counters are SFTPGo share uses, and may include browsing or interrupted transfers rather than distinct recipients.
5. Set an optional password of at least eight characters. For private or sensitive material, use a strong password and a short expiry.
6. Read the confirmation carefully and create the share. The storage root itself cannot be shared.
7. While internet sharing is verified and online, return to **Sharing** to copy the recipient link. **Copy ZIP link** preserves the direct archive link for read-capable shares. Do not distribute the bare hostname as a file link.

Choose read-only access unless recipients need to submit files. Explicit upload-capable anonymous links write directly to the selected folder and reject overwrites. Use a registered account with approval required if you want to inspect incoming files before they are visible.

### Friendly share names and passwords

Instead of a random link, choose **Create a friendly link** or **Edit friendly link** in the share row. A memorable name is 3–48 lowercase letters, numbers or hyphens; the UI normalises case and spaces.

For example, an administrator's friendly link may look like `https://cloud.example.com/f/project-files`. Use your actual verified hostname, not this example.

- Passwords are optional and independent of the name. An unprotected readable URL is guessable. Confirm the warning only if you knowingly intend to permit access to anyone who has or guesses that link.
- Changing a name invalidates the previous friendly name but does not invalidate the original random-ID link. Removing a friendly name also leaves the original share usable.
- A password change applies to the native share itself, including its original link. Renaming an already protected share retains its password unless you explicitly choose to remove or replace it.
- Use **Revoke** when you need to invalidate the entire share, including its friendly name and original link.

Treat links as access credentials, particularly unprotected links. Send a protected link's password using a separate private channel. Do not put real share URLs or passwords in public issue reports.

## Managed accounts

Registered users operate in their assigned folders through the public user portal. They never receive administrator access. Create a separate account for each person.

1. Start at **Files** and make a dedicated directory for the person or purpose.
2. Open **Users → New user**. Choose a username and initial passphrase of eight or more characters (avoid reused or common passwords; no mandatory symbols).
3. Use **Choose folder** to browse the storage and select one existing specific folder. The storage root is forbidden. Assignments cannot overlap another user's folder, including its ancestors or descendants.
4. Enter a storage quota in MiB.
5. Select only the required permissions.

| Permission | Effect |
|---|---|
| Browse assigned folder | View file and folder names in the workspace |
| Download files | Download individual files or selected ZIPs |
| Upload files | Submit ordinary files subject to quota and upload approval |
| Create folders and rename | Make subfolders and rename ordinary files without overwriting; no destructive delete |
| Create share links | Create scoped, read-only delegated folder shares when view and download permissions are also granted |

6. Enable **Require admin approval for uploads** if submitted files must remain hidden until reviewed.
7. Confirm account creation. Start verified internet sharing, then use the sign-in link displayed in **Users**; it ends in `/account`. Send the username and passphrase privately and separately from the invitation where practical.

Under **Managed accounts**, select a user to change their folder, permissions, quota, passphrase or enabled state. Saving changed account policy revokes active sessions and delegated links. Disabled accounts cannot sign in or access existing user-created links. Retained account records preserve administrative history; the UI provides disabling rather than destructive account deletion.

The workspace displays only the assigned scope as its root. A registered user can share that assigned folder or a subfolder if authorised. Their delegated links use the `/account/share/` namespace and may be random or memorable, password-protected or unprotected, and expiry-limited or non-expiring. A delegated share is read-only. Its access is still checked against its owner's current enabled state, permissions and folder assignment. Changing its name replaces the previous URL; explicit password removal requires a public-access confirmation.

### Upload approval

For a user with approval required, the incoming file is staged in private installation storage, outside recipient-visible directories.

1. In **Users → Upload review**, inspect the username, intended relative path, submission time and size.
2. Select **Inspect file** to download the staged copy for inspection. Treat any unfamiliar file as untrusted; do not execute macros or programs from submissions.
3. Choose **Approve** to publish the file into its assigned folder only if the destination, quota and policy remain valid. Approval will not overwrite an existing file.
4. Choose **Reject** to discard the pending copy. This does not remove previously approved files.

A change to account policy may prevent approval of an older pending upload. Reject that submission and request a new upload under the new policy rather than copying around the controls. Use the account's **Access history** to inspect recent actions.

### Storage and transfer limits

- The desktop enforces a 10 GiB application-level overall actual-storage bound, up to 10,000 storage entries, user-defined quotas and concurrent upload reservations. Existing files and pending uploads count towards the relevant checks. Uploads are also constrained by available space.
- Most browser uploads and individual folder-browser downloads are capped at 100 MB. A selected ZIP accepts up to 100 individual files and 100 MB combined. Supported previews are capped at 25 MB. The native direct ZIP uses SFTPGo's archive stream; provider and network limits still apply.
- Registered-user operations exclude symlinks, special files and multiply linked regular files. Do not place alternate mounts or manually change folder assignments while serving files.
- SFTPGo's internal statistics may lag direct registered-user file operations. Application-level usage checks are designed to account for both paths, but external programmes that write to the storage directory are outside those controls. Avoid manual modification while public access is running.

Treat all limits as alpha safeguards, not contractual capacity guarantees.

## Connect the internet

You can use storage locally without starting a tunnel. Internet access always requires your explicit confirmation. A verified public window may make **all unexpired shares and enabled accounts** reachable according to their own access rules; review them before starting.

### Option A — temporary Cloudflare address

No custom domain is required. Open **Tunnels → Start internet sharing**, choose **Temporary**, enter the duration and confirm **Start sharing**. A temporary address is assigned by Cloudflare; it may change after restart and is intended for testing. Temporary service availability is not guaranteed.

Once the connection is verified, copy a particular folder or user portal link rather than the bare hostname.

### Option B — persistent custom domain

Add your domain to your own Cloudflare account first. You need permission to manage its DNS and the relevant tunnel account.

1. In **Tunnels → Cloudflare custom domain**, choose **Connect Cloudflare**.
2. Sign in on Cloudflare's official consent page, review the requested DNS Write, Zone Read and Cloudflare One Connectors Write scopes, and authorise only if you intend to allow those operations.
3. Return to Cloud, choose **Find zones**, select your own active zone and enter an unused full subdomain, for example `cloud.example.com`.
4. Choose **Preview changes**. Verify the subdomain and confirm creation of the tunnel and proxied DNS CNAME only if correct. Existing conflicting DNS records are not overwritten.
5. After the app reports the saved custom domain, open **Start internet sharing**, choose **Custom domain** and confirm. The app verifies the public HTTPS connection before serving files.

There are two separate states:

| State | Meaning |
|---|---|
| Configured named tunnel | The app has saved its owned DNS/tunnel identity and private connector credential. It survives ordinary management-session expiry and can be reused. It is **not** necessarily online. |
| Cloudflare management authorisation | A short-lived OAuth grant used to list zones, create or remove owned remote resources. It expires after at most 15 minutes and is not required to keep an already-configured tunnel running. |

You do not need to sign into Cloudflare again just to restart an already-configured custom-domain tunnel. Re-authorise management when changing or removing resources. **End management session** discards that temporary local grant but is not a stop-sharing action.

#### Manual fallback

If one-click authorisation is unavailable, use the **Manual setup: Cloudflare API tokens** link. Create a token scoped to the intended account and zone, with Account Cloudflare Tunnel Edit (or the equivalent tunnel/connector management permission), Zone Read and DNS Edit. Limit its resources to the intended account/domain. See Cloudflare's [API token documentation](https://developers.cloudflare.com/fundamentals/api/get-started/create-token/).

Paste that limited token into **Manual provisioning token** inside the app, use **Find zones**, preview and confirm. Do not use a global API key or share the token with anyone. Revoke the temporary token in Cloudflare when it is no longer required. The app keeps the newly provisioned connector credential, not the broad provisioning token.

#### Remove owned resources

First stop sharing. Expand **Manage Cloudflare resources**, authorise management again (or supply a fresh appropriate scoped token), and choose **Remove resources**. Confirm only the hostname and tunnel shown. This removes the saved owned resources and does not delete your local files. If you manually changed Cloudflare records meanwhile, resolve any ownership conflict carefully rather than deleting unrelated records.

## Start, stop and verify

The default desktop login entry starts local management/storage when you sign into the desktop account. It never automatically publishes sharing after a restart.

- **Start sharing:** choose a connection and 1–1440 minutes, or 0 for no time-based expiry. The countdown includes startup/verification. Unlimited still stops on manual stop, reboot, host shutdown or safety failure.
- **Stop sharing:** closes public access and leaves local storage available. Shares and permitted users can be reached again when you explicitly open another verified window.
- **Emergency stop:** under **Services**, disconnects the tunnel and stops local file storage. Use it to stop all file access. Restore local storage in Services before creating another public window.
- **Sign out:** ends your administrative browser session but does not stop internet sharing. Use Stop sharing when you want recipients to lose online access.

A bare public hostname intentionally returns 404 as part of the connector verification design. Test using a specific share or the `/account` portal, preferably from a second network/device with a harmless file. Do not turn a tunnel towards the private management or storage ports to fix a failed connection.

Keep the host powered, connected and awake. Network loss, missing heartbeat or invalid verification can cause sharing to close. Check your router, firewall and official provider documentation when necessary; do not disable safety checks.

## Back up and restore

### Configuration snapshots

In **Backups**, choose **Create snapshot** to save preferences, schedule and budget configuration. The application keeps the latest 25 snapshots in its existing management database. Go private before choosing **Restore** and confirming a snapshot.

This does **not** back up your files, users, passwords, sharing records, pending submissions, tunnel credentials or DNS. Snapshots are not protection against loss of the main disk/database.

### Complete local backup (manual)

The desktop edition has no one-click full backup, cross-machine migration or automated data restore. For an important installation, make independent encrypted backups and practise restoring a disposable copy.

1. Stop internet sharing, then use Emergency stop to stop local file access.
2. Close the desktop app and stop its remaining local console process if necessary. From the trusted local terminal, the app-owned launcher supports:

   ```bash
   ~/.local/share/oliseyenum-cloud/cloud stop
   ```

   Ensure its services have stopped before copying databases. Do not kill unrelated operating-system services.

3. Copy the private installation's `data/` and `vault/` directories (under `~/.local/share/oliseyenum-cloud/`) and the actual dedicated storage folder shown in **Settings**. If using the default storage, that is the `shared/` directory under the installation. If you chose another parent folder, back up the selected `Oliseyenum Cloud` directory separately. Keep the storage-root marker associated with the corresponding data backup.
4. Preserve ownership, private permissions and file contents. Include the management database, workspace and alias databases, pending-upload staging, SFTPGo databases/configuration, and private connector/storage credentials in a securely encrypted backup. Never commit these to GitHub or share them in support messages.
5. Backup copies may themselves contain file access credentials, password hashes, private filenames and pending submissions. Keep them offline or otherwise protected and maintain more than one tested copy.

For recovery, prefer the same ordinary OS user, original directory paths, original provider account and a compatible app version. Keep the current installation private and make an independent backup before attempting any restoration. Restore data and vault state as a consistent set with the corresponding files, preserving private permissions. Do not restore stale runtime PID, lock, event-socket or lease files from `run/`; recreate the private runtime directory if needed. Do not copy unknown databases into a working installation.

Managed-folder and delegated-link checks bind to the directory identity. A copied folder on a new disk may have a different identity even if its path looks the same. Re-save the account assignment in the admin console after verifying the intended folder; this revokes old sessions and delegated links. SFTPGo configuration may contain absolute paths, so arbitrary cross-machine restoration requires manual reconciliation. A local connector credential cannot recover Cloudflare-side DNS/tunnel resources that have already been deleted.

Restart privately, test login and a local sample file, review all users and links, then explicitly test internet sharing. If in doubt, contact support before changing stored paths or replacing databases.

### Password and installer recovery

Change a known administrator passphrase in **Security**; this revokes existing admin sessions. If it is forgotten, the trusted local OS owner can use the launcher **reset** command:

```bash
~/.local/share/oliseyenum-cloud/cloud reset
```

Enter the new passphrase privately in Terminal. This is a local recovery command, not a public password-reset service. A fresh installer deliberately refuses existing data and occupied ports. Never delete a working installation just to make a preflight pass; take backups and follow the release's documented update procedure, or contact support.

## Safe operating checklist

- Keep the OS and native dependencies maintained; use trusted releases and verified packages.
- Use distinct strong passphrases and keep private credentials out of source control.
- Grant only the folder and permissions each user needs.
- Avoid exposing sensitive material through guessable or non-expiring links.
- Revoke unused links, disable unused accounts, review submissions and audit history.
- Review the public window before opening it; stop sharing when finished.
- Test on synthetic files before using important data. Keep offline encrypted backups.

See [Privacy](PRIVACY.md), [Troubleshooting](TROUBLESHOOTING.md) and [Architecture](ARCHITECTURE_OVERVIEW.md) for more details.

[Oliseyenum Studio](https://oliseyenum.tech) · [support@oliseyenum.tech](mailto:support@oliseyenum.tech)
