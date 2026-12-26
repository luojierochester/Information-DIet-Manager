from __future__ import annotations

from datetime import date, datetime, timezone
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts.check_npm_audit import AuditPolicyError, _advisories, check, main


ADVISORY = "https://github.com/advisories/GHSA-example"


def policy(*entries: dict[str, str]) -> dict[str, object]:
    return {"schema_version": 1, "allowed": list(entries)}


def allowed(url: str, expires: str = "2026-12-31") -> dict[str, str]:
    return {"url": url, "expires": expires, "reason": "synthetic test policy"}


def report(*urls: str) -> dict[str, object]:
    return {
        "vulnerabilities": {
            "demo": {
                "severity": "high",
                "via": [{"source": 1, "url": url, "severity": "high"} for url in urls],
            }
        }
    }


class NpmAuditPolicyTests(unittest.TestCase):
    def test_empty_report_is_accepted(self) -> None:
        self.assertEqual(check({"vulnerabilities": {}}, policy()), [])

    def test_malformed_report_is_rejected(self) -> None:
        with self.assertRaisesRegex(AuditPolicyError, "missing the vulnerabilities"):
            check({}, policy())

    def test_policy_schema_version_is_required(self) -> None:
        with self.assertRaisesRegex(AuditPolicyError, "schema_version"):
            check({"vulnerabilities": {}}, {"allowed": []})

    def test_policy_schema_version_must_be_one(self) -> None:
        with self.assertRaisesRegex(AuditPolicyError, "schema_version"):
            check({"vulnerabilities": {}}, {"schema_version": 2, "allowed": []})
        with self.assertRaisesRegex(AuditPolicyError, "schema_version"):
            check({"vulnerabilities": {}}, {"schema_version": True, "allowed": []})

    def test_policy_url_must_be_a_github_advisory(self) -> None:
        with self.assertRaisesRegex(AuditPolicyError, "GitHub Advisory URL"):
            check(
                report(ADVISORY),
                policy({"url": "https://example.invalid/advisory", "expires": "2026-12-31", "reason": "synthetic"}),
                today=date(2026, 11, 26),
            )

    def test_policy_reason_is_required(self) -> None:
        with self.assertRaisesRegex(AuditPolicyError, "non-empty reason"):
            check(
                report(ADVISORY),
                policy({"url": ADVISORY, "expires": "2026-12-31"}),
                today=date(2026, 11, 26),
            )

    def test_policy_reason_cannot_be_blank(self) -> None:
        with self.assertRaisesRegex(AuditPolicyError, "non-empty reason"):
            check(
                report(ADVISORY),
                policy({"url": ADVISORY, "expires": "2026-12-31", "reason": "  "}),
                today=date(2026, 11, 26),
            )

    def test_explicit_advisory_is_accepted_before_expiry(self) -> None:
        accepted = check(
            report(ADVISORY),
            policy(allowed(ADVISORY)),
            today=date(2026, 11, 26),
        )
        self.assertEqual(accepted, [f"demo ({ADVISORY})"])

    def test_unknown_advisory_is_rejected(self) -> None:
        with self.assertRaisesRegex(AuditPolicyError, "Untracked npm audit findings"):
            check(report(ADVISORY), policy())

    def test_expired_policy_is_rejected(self) -> None:
        with self.assertRaisesRegex(AuditPolicyError, "expired"):
            check(
                report(ADVISORY),
                policy(allowed(ADVISORY, "2026-11-25")),
                today=date(2026, 11, 26),
            )

    def test_duplicate_findings_are_reported_once(self) -> None:
        accepted = check(
            report(ADVISORY, ADVISORY),
            policy(allowed(ADVISORY)),
            today=date(2026, 11, 26),
        )
        self.assertEqual(accepted, [f"demo ({ADVISORY})"])

    def test_transitive_package_reference_inherits_advisory(self) -> None:
        audit = {
            "vulnerabilities": {
                "vue": {"severity": "high", "via": ["@vue/server-renderer"]},
                "@vue/server-renderer": {
                    "severity": "high",
                    "via": [{"source": 1, "url": ADVISORY, "severity": "high"}],
                },
            }
        }
        accepted = check(
            audit,
            policy(allowed(ADVISORY)),
            today=date(2026, 11, 26),
        )
        self.assertEqual(
            accepted,
            [f"@vue/server-renderer ({ADVISORY})", f"vue ({ADVISORY})"],
        )

    def test_non_list_via_is_rejected(self) -> None:
        audit = {
            "vulnerabilities": {
                "demo": {"severity": "high", "via": {"url": ADVISORY}},
            }
        }
        with self.assertRaisesRegex(AuditPolicyError, "invalid via field"):
            check(audit, policy(allowed(ADVISORY)), today=date(2026, 11, 26))

    def test_default_expiry_check_uses_utc_date(self) -> None:
        fake_now = datetime(2026, 11, 26, 0, 30, tzinfo=timezone.utc)
        with patch("scripts.check_npm_audit.datetime") as mock_datetime:
            mock_datetime.now.return_value = fake_now
            with self.assertRaisesRegex(AuditPolicyError, "expired on 2026-11-25"):
                check(report(ADVISORY), policy(allowed(ADVISORY, "2026-11-25")))
            mock_datetime.now.assert_called_once_with(timezone.utc)

    def test_advisories_does_not_recurse_into_yielded_advisory_dict(self) -> None:
        nested = {
            "source": 1,
            "url": ADVISORY,
            "severity": "high",
            "inner": {"source": 2, "url": "https://github.com/advisories/GHSA-nested"},
        }
        self.assertEqual(list(_advisories([nested])), [nested])

    def test_cli_exits_one_on_policy_breach(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            audit_path = Path(tmp) / "audit.json"
            policy_path = Path(tmp) / "policy.json"
            audit_path.write_text(json.dumps(report(ADVISORY)), encoding="utf-8")
            policy_path.write_text(json.dumps(policy()), encoding="utf-8")
            code = main(["--input", str(audit_path), "--policy", str(policy_path)])
            self.assertEqual(code, 1)
