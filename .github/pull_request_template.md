## Summary

<!-- Describe the resulting behavior and why this change preserves the Founding Principle ("Manage the information you take in every day just like you manage your diet."). -->

## Privacy & Governance Checklist

- [ ] Contains **no** capability keys, `.credentials.json`, `.llm_config.json`, API keys, `.sqlite3` databases, model weights, or personal browsing screenshots.
- [ ] `scripts/check_repository_hygiene.py` passes cleanly.
- [ ] Unvalidated analysis/metrics remain explicitly labeled as experimental (and synthetic paper runs emit `SYNTHETIC_SMOKE_ONLY`).
- [ ] Cross-layer parity invariants checked if touching URL privacy params, category labels, extension version, circadian dwell fields, or AI Nutritionist routes (see `CONTRIBUTING.md`).

## Verification Matrix (Report Each Boundary Separately)

- [ ] **Unit / Fixture tests** (synthetic data & temp DBs only)
  - Command(s) & result:
- [ ] **Real Chromium E2E** (isolated profile & temp Python env — required for auth, requests, collection, popup, deletion, backup, or recovery changes)
  - Command(s) & result:
- [ ] **Live ML inference / training** (separate ML environment — mark N/A if untouched)
  - Environment & result:
- [ ] **GitHub Actions CI** (Windows / Python 3.12 / Node 24 Quality workflow)
  - Run link / status:

## Build Warnings & Remaining Limitations

<!-- Note any bundle size warnings, skipped environments, or follow-up items honestly. -->
