# Security Policy

Information Diet Manager is an open-source, **local-first desktop application** designed for each user to run on their own machine (primarily Windows 10/11 + Chrome). It is **not** a hosted multi-tenant cloud service.

## Supported Versions

| Version / Branch | Security Updates |
| --- | --- |
| `main` (current preview, extension `0.5.0`) | Supported |
| Older snapshots / commits | Best-effort; please upgrade to `main` |

## Loopback Threat Model & Dual-Key Isolation

- The FastAPI service binds strictly to loopback (`127.0.0.1`) with proxy header trust disabled and checks peer IP, `Host`, allowed `Origin`, and Bearer capability tokens on every request.
- Two independent keys (`secrets.token_urlsafe(32)`) are stored in a per-user credentials file hardened with explicit OS ACLs on Windows (current user + `SYSTEM` only) and `0o600` on POSIX:
  - **`collector_token`** (extension pairing): write-scoped to the 6 collection/pairing routes (`POST /collect`, `POST /collect/batch`, `POST /collect/visit`, `POST /collect/feed`, `GET /diet/pulse`, `GET /session`). Cannot read, export, or delete archived records.
  - **`admin_token`** (workbench UI): full local read, analysis, export, restore, and delete access; kept in browser memory only.
- Database sidecars (`.fts5`, `.curation.sqlite3`, `.nutrition.sqlite3`, `.diet_mode.json`) inherit private user-only permissions where supported.
- **Out of scope:** Malware, browser compromise, or privileged accounts running as the same Windows user or Administrator; physical disk theft without OS disk encryption; exposing the loopback service behind a public reverse proxy. See [docs/local-security-and-recovery.md](docs/local-security-and-recovery.md) for full boundaries.

## Reporting a Vulnerability

**Please do not report security vulnerabilities in public GitHub issues or pull requests.**

1. **Preferred channel:** Use **GitHub Private Vulnerability Reporting** (*Security → Advisories → Report a vulnerability*) on this repository.
2. **Fallback email (owner action required):** `[OWNER-TO-FILL: security contact email — do not commit a personal address before choosing a dedicated reporting mailbox]`

### What to Include

- Affected component (`src/hyh/`, `chrome-extension/`, `frontend/`, `scripts/`, or dependency lockfile) and commit SHA / extension version.
- Minimal reproduction steps using **synthetic data and a temporary database only**.
- Potential impact (e.g., loopback auth bypass, token scope escalation, XSS/CSP escape, URL credential leak, path traversal).

### What NOT to Include

- **Never attach** real `*.credentials.json` files, `admin_token` / `collector_token` values, `*.llm_config.json` files, API keys, or personal `*.sqlite3` / browsing backup exports.

## Response Expectations

This is a maintainer-driven open-source preview. The maintainer aims to acknowledge private reports promptly, verify impact in an isolated environment, coordinate a fix on `main`, and credit reporters who wish to be acknowledged once a patch is published.

## Key Rotation for Users

If you suspect a local capability key was exposed, stop the service immediately and run:

```powershell
.\.venv\Scripts\python.exe scripts/rotate_local_keys.py
```

Then disconnect and re-pair the Chrome extension and reconnect the local workbench.
