# Privacy and data handling

Oliseyenum Cloud is a self-hosted Linux desktop alpha developed by [Oliseyenum Studio](https://oliseyenum.tech). This document describes the current application design, not a guarantee that any particular deployment is secure or suitable for regulated information.

## Local by default

Your selected storage directory and application state live on the machine where you install Cloud. Local management works without a Cloudflare account or an internet-sharing tunnel. The desktop starts privately; an internet-sharing window opens only after the administrator confirms it.

The app does not include a Studio-hosted file-storage backend or built-in product telemetry. It does not upload your storage contents to Oliseyenum Studio. Installing dependencies may contact package repositories, and using a Cloudflare connector is a separately chosen network operation.

## Information stored locally

| Data | Why it exists |
|---|---|
| File contents, names and chosen storage path | Store files and identify the selected workspace |
| Administrator and managed-user usernames/password hashes, access policies, session records and share configuration | Authenticate users and enforce allowed operations |
| Managed-user history and review queue (including relative paths and metadata) | Let the administrator review and manage activity |
| Pending-upload files | Isolate unapproved submissions from recipient-visible storage |
| Aggregate transfer counters, device/resource samples and administrative audit history | Show local operational state and diagnostics |
| Cloudflare tunnel/DNS identity and connector credential | Reuse a configured named tunnel |
| Configuration snapshots | Restore selected server preferences, schedule and budget values |

Administrator and managed-user passwords, and delegated share passwords, are hashed using Argon2id rather than stored in plaintext by the application. Native share password management is handled by SFTPGo. Session identifiers are random and hashed in local state; public account sign-in uses a Secure, HttpOnly, SameSite cookie. The private administrator console uses loopback HTTP and must not be exposed externally. State and credential files need private OS permissions.

Aggregate transfer records contain direction/channel and byte counts; they are not a detailed per-recipient tracking programme. Managed-user history records actions and relative paths for local administrative review. Current housekeeping limits the admin audit history to 5,000 records, manages up to 1,000 recorded events per account, and removes older resource and transfer metrics on a seven-day basis. Configuration snapshots retain up to 25 copies in local state. Exact retention also depends on whether monitoring is running and whether you keep separate backups. Pending submissions and account/share records are retained until handled or revoked according to application rules; a copied backup has its own independent lifetime.

Do not give access to installation files, backups, credential files, databases or process logs to recipients. A local administrator or another programme running under the same trusted desktop OS account can access local data; this desktop edition does not create a separate operating-system security identity for every workspace.

## Cloudflare and internet sharing

When you choose to start internet sharing, Cloudflare processes the public HTTPS connection, network traffic and relevant request information as part of its tunnel service. This is external to Oliseyenum Studio. The app is not an end-to-end encrypted file-sharing protocol: HTTPS and the tunnel provide transport protection, but the local machine and connection provider must be trusted. Review Cloudflare's own terms, policies and controls before deciding to share sensitive information. See [Cloudflare's privacy policy](https://www.cloudflare.com/privacypolicy/).

One-click Cloudflare authorisation uses a public application ID, a short-lived OAuth state and S256 PKCE. The user signs in to their own Cloudflare account and grants the permissions needed to find their own zones and create/remove owned tunnel and DNS records. The app keeps the temporary management access grant in memory for at most 15 minutes and does not request a refresh token. Ending the local management session discards that local grant. The authorisation may still appear in your Cloudflare connected applications; revoke provider-side consent there if desired.

For manual setup, use a least-privilege API token scoped to your own account and intended zone; never use a global API key. A named tunnel's private, narrower connector credential is saved locally so the app can reuse it without a new management authorisation. Do not share that credential or publish it in a source archive. Remove owned remote resources only after going private and explicitly confirming the relevant hostname.

The OAuth client configuration distributed in source contains a **public** application identifier and permission identifiers, not a user's own token, password or client secret.

## Shared links and registered users

A folder share grants access to the specific folder chosen by its administrator, not the whole storage root. Unprotected links can be used by anyone who knows them. Readable custom names are also guessable; make an unprotected custom name only after consciously accepting that risk. Choose a password and a short expiry for restricted sharing, and distribute the password separately.

Registered accounts are restricted to their individual folder assignment and permissions. Users may be able to create delegated read-only shares, upload files or rename files if authorised. Require approval when uploaded files must first remain private. Changing account policy revokes sessions and delegated links; disabling an account removes access. Revoking a native share invalidates both its original and friendly links. Renaming only a native friendly link leaves the original random link in place.

Once a recipient has downloaded a file, removing a link or stopping sharing cannot erase that recipient's copy. Consider what the recipient may do with any files you allow them to download.

## Backups, support and security

Backups can contain highly sensitive information, including files, credentials, password hashes and private metadata. Store full backups securely, ideally encrypted and offline, and decide their retention separately. Do not upload them to a public repository.

If you need help, contact [support@oliseyenum.tech](mailto:support@oliseyenum.tech) or visit [Oliseyenum Studio](https://oliseyenum.tech). Describe the problem using redacted screenshots, app version and synthetic examples. Do not send administrator or user passphrases, Cloudflare tokens, session cookies, connector credentials, API keys, live private share URLs, databases or personal files. Report suspected vulnerabilities privately via the project's security reporting channel when available; see [SECURITY.md](../SECURITY.md).

For operational guidance, see the [administrator guide](ADMIN_GUIDE.md) and [architecture overview](ARCHITECTURE_OVERVIEW.md).
