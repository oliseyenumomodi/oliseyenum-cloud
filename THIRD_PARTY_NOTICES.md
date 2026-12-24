# Third-party notices

The original Oliseyenum Cloud code is MIT-licensed; the dependencies below are separate components licensed by their respective authors. No third-party executable or wheel is vendored in this source distribution. The installer fetches pinned Python packages, and users install the verified native prerequisites independently.

The [CycloneDX runtime SBOM](docs/runtime.cdx.json) records the locked Python versions, package hashes and declared licences. The wheel distributions include their own licence files. Preserve them if redistributing an assembled binary or bundled wheelhouse.

| Python dependency | Version | Declared licence |
| --- | --- | --- |
| annotated-doc | 0.0.7 | MIT |
| annotated-types | 0.8.0 | MIT |
| anyio | 4.16.0 | MIT |
| argon2-cffi | 25.1.0 | MIT |
| argon2-cffi-bindings | 26.2.0 | MIT |
| certifi | 2026.11.20 | MPL-2.0 |
| cffi | 2.1.1 | MIT-0 |
| click | 8.5.1 | BSD-3-Clause |
| cryptography | 51.0.1 | Apache-2.0 OR BSD-3-Clause |
| fastapi | 0.168.1 | MIT |
| h11 | 0.16.0 | MIT |
| httpcore | 1.0.9 | BSD-3-Clause |
| httpx | 0.29.0 | BSD-3-Clause |
| idna | 3.22 | BSD-3-Clause |
| opentelemetry-api | 1.46.1 | Apache-2.0 |
| psutil | 7.2.2 | BSD-3-Clause |
| pycparser | 3.12 | BSD-3-Clause |
| pydantic | 2.14.4 | MIT |
| pydantic-core | 2.50.5 | MIT |
| starlette | 1.10.0 | BSD-3-Clause |
| typing-extensions | 4.16.0 | PSF-2.0 |
| typing-inspection | 0.4.5 | MIT |
| uvicorn | 0.57.0 | BSD-3-Clause |

## Native prerequisites

- [SFTPGo](https://github.com/drakkan/sftpgo) — AGPL-3.0 (upstream licence governs that separate service). No SFTPGo binary or modified SFTPGo source is bundled.
- [cloudflared](https://github.com/cloudflare/cloudflared) — Apache-2.0; separate connector, not bundled.
- Python, Linux, xdg-utils, Zenity and vnStat are independently installed system tools; their respective upstream/distribution licence terms apply.

Cloudflare is a third-party service; using tunnels or OAuth is subject to its own terms and privacy policies. Oliseyenum Studio is not affiliated with or endorsed by Cloudflare or SFTPGo. Consult upstream licence files for redistribution conditions. This notice is informational and is not legal advice.
