# Architecture overview

Oliseyenum Cloud separates private administration, local file data and internet-facing recipient requests. This guide describes the per-user desktop alpha. It is not a formal security certification.

```text
Trusted Linux desktop account
  Browser (private console, 127.0.0.3:9101)
           |
    Local admin API ------------------ Local policy/state, credentials
           |                                      |
    Dedicated SFTPGo API (loopback)              Managed workspace data
           |                                      |
    Selected private storage <--------------------+
           ^
           | scoped share operations / account-assigned folder checks
    Public recipient gateway (127.0.0.2:9102)
           ^
           | verified, lease-bound connector
       Cloudflare HTTPS
           ^
    Recipient browser (share link or /account)
```

The remaining readiness/monitoring listener is loopback-only. Internet traffic is never routed to the administrator console or raw SFTPGo API. A bare public hostname intentionally provides only a 404/verification response; the recipient gateway admits explicitly supported share and account paths.

## Application components

| Component | Role |
|---|---|
| `app.py`, `store.py` | Private admin API, local state, authentication, audit and configuration snapshots |
| `local.py`, `local_runtime.py`, `install-local.sh`, `linux/private.sh` | Private per-user installation, desktop entry and owned process lifecycle |
| `transfers.py`, `provision.py` | Dedicated SFTPGo setup and bounded transfer operations |
| `gateway.py`, `share_browser.py`, `share_aliases.py` | Scoped recipient HTTP routes, safe folder browsing/downloads, native share password and friendly alias mapping |
| `workspace_accounts.py` | Independent managed-user sessions and policies, assigned folder operations, quarantine and approval, delegated links, quotas and shared upload reservations |
| `provider.py`, `connector.py`, `oauth.py` | Cloudflare resource preview/provisioning, locally managed connector and memory-only public-client OAuth grant |
| `control.py`, `events.py` | Lease and verification lifecycle, resource monitoring, best-effort transfer accounting |
| `static/`, `assets/` | Admin, recipient and workspace interfaces and Studio branding |

## Trust boundaries

- Local administration uses a private loopback session and origin/CSRF enforcement. Admin credentials are different from recipient link passwords and managed-account credentials.
- The public gateway allows only explicit recipient operations. Native shares use SFTPGo share IDs/passwords, expiry, scopes and use limits, not exposed administrative API credentials.
- Friendly aliases map to existing scoped shares; they do not select arbitrary paths. Unprotected readable aliases require administrator confirmation, and protected names retain their protection unless explicitly changed.
- Managed accounts are restricted to a specific non-overlapping assigned folder. Their operations validate paths using descriptor-relative filesystem traversal, reject symlinks and unsafe file types, enforce permissions and quota, and use separate HTTPS sessions tied to the active sharing window. The desktop processes run under one trusted OS identity.
- Approval-required uploads are staged outside public storage. The administrator decides whether a file can be promoted, with no overwrite and continued policy/quota checks.
- A delegated account link is bounded to the user's authorised folder and current policy, and carries read-only access. Revocation, policy changes and lease shutdown invalidate access.
- Named connector credentials remain on the machine. Temporary Cloudflare management authorisation only permits the agreed provisioning operations and is not needed for ordinary connector runtime.
- The public window must be explicitly opened and externally verified; expiry, heartbeat and safety closure limit reachability. Restart defaults to private mode.

This design is not a sandbox for mutually untrusted programmes sharing your desktop OS account. For the alpha, use one trusted account or a disposable VM and a non-sensitive file collection. Keep operating-system hardening and independent backups.

## Testing, limitations and contribution

The project includes disposable HTTP/database/filesystem integration tests and real SFTPGo transfer tests. Browser fixtures use synthetic accounts/files and isolated loopback HTTPS to exercise the recipient sign-in and file manager, in addition to administrative and public-share layouts. See [verification record](TESTS.md) for specific executed tests and limitations.

Live Cloudflare authorisation was exercised in development, and the project owner reported a successful download through a configured named connection. That is not an independent external test matrix: a second account, clean distribution/version matrix, sustained adverse-network tests, accessibility review and production security assessment remain outstanding. Temporary Cloudflare endpoints are intended for testing and have no availability guarantee. The Linux desktop edition is not certified for Windows, macOS or mobile-host installation, hostile multi-tenant hosting or regulated workloads. The older, unsupported system-wide experiment has separate Unix service identities but lacks the desktop account/alias workflow and has its own incomplete verification matrix.

Contributors should add tests with synthetic data and mocked external providers, keep privileged/native integrations constrained, and never commit local runtime state, user files, credentials or live links. Do not weaken the lease, path, quota or authorisation checks to make a test succeed.

[Oliseyenum Studio](https://oliseyenum.tech) · [support@oliseyenum.tech](mailto:support@oliseyenum.tech)
