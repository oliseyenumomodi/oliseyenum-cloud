# Security and responsible disclosure

Oliseyenum Cloud is a desktop alpha. There is no claim of penetration-testing certification, formal security audit, enterprise compliance or production hardening.

## Report a vulnerability privately

Send a concise report to **support@oliseyenum.tech** (Oliseyenum Studio). If GitHub private vulnerability reporting is available, use the Security tab. Do not submit a public issue containing credentials, private file paths, share tokens, provider tokens or exploit details. Include version, affected endpoint and reproduction steps using disposable data; do not send real customer files.

We welcome responsible reports and will review them as capacity allows. No response-time or support SLA is promised.

## Operational boundaries

- Public access is off by default on start-up. The administrator console is loopback-only and not an ingress target for Cloudflare.
- Use a dedicated trusted Linux account or disposable VM; the desktop services share the same OS identity. The alpha does not isolate them with separate privileged OS identities.
- Reviewed code enforces folder scopes, session and lease checks, upload quarantine, no-follow path handling, and revocation. A malicious host user, compromised provider account, filesystem race or code-execution flaw may defeat these boundaries.
- Choose long, unique passwords for externally reachable accounts, even though the application accepts 8+ characters. Cloudflare setup OAuth is not MFA for your recipient accounts. A public friendly link can be guessed; enable password protection for non-public materials.
- Configure a Cloudflare rate limit and do not override the gateway's no-store response policy with cache rules. Verify expiry/revocation externally before sharing sensitive material. A downloaded copy cannot be retrieved by revoking a link.
- Back up storage and local configuration securely. Do not expose real client data until you independently review and test the deployment.

See [Privacy and data handling](docs/PRIVACY.md) and [Test evidence](docs/TESTS.md).
