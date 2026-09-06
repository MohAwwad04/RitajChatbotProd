#!/usr/bin/env python3
"""CI gate: the disclosures match the code, and match each other.

Two privacy documents exist — the served page (`src/ritaj/static/privacy.html`)
and the store submission copy (`chrome-extension/store/privacy-policy.md`) — and
they drifted from reality on three separate points at once:

  * they named **Groq** as the model host after the provider had changed;
  * they said **no names are collected** while the web portal gated every chat
    behind a name field and sent it to the backend with each message;
  * the store listing said **independent student project** while the generation
    system prompt introduced the assistant as the *official* Birzeit helper.

A privacy policy that is checked only by reading is a privacy policy that drifts.
These assertions are derived from the code and configuration wherever possible,
so a future change to either has to update the disclosure to stay green.

Usage: python scripts/check_privacy.py
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

# The disclosures are checked against the configuration the service actually
# runs with, not against numbers restated here. See REQUIRED / LOGGING_CLAIMS.
from ritaj.config import settings  # noqa: E402

HTML = ROOT / "src" / "ritaj" / "static" / "privacy.html"
MARKDOWN = ROOT / "chrome-extension" / "store" / "privacy-policy.md"
SUBMISSION = ROOT / "chrome-extension" / "store" / "SUBMISSION.md"
MANIFEST = ROOT / "chrome-extension" / "manifest.json"
PORTAL_SRC = ROOT / "ritaj-student-portal" / "src"

# Claims that were true of an earlier build and are false now, or that cannot be
# supported at all.
FORBIDDEN = [
    (re.compile(r"\bGroq\b"), "names Groq as the model host",
     # The provider-change note is allowed to mention it by name.
     re.compile(r"(?i)earlier version of this policy named groq|كانت نسخة سابقة")),
    (re.compile(r"(?i)\bprivacy[- ]complete\b"), "claims 'privacy complete'", None),
    (re.compile(r"(?i)\bnothing is (?:collected|stored)\b"),
     "claims nothing is collected", None),
    (re.compile(r"(?i)\bcompletely (?:private|anonymous)\b"),
     "claims complete privacy/anonymity", None),
    (re.compile(r"(?i)\b(?:we are|this is) an official\b"),
     "claims to be official", None),
    (re.compile(r"(?i)\bguarantee[sd]?\b.{0,30}\b(accurate|correct|up.to.date)\b"),
     "guarantees accuracy", None),
]

# Every document must positively state these.
#
# The retention and logging-mode entries are DERIVED from the running config,
# not written down here. A gate that restates a constant is a second copy of it,
# and the two drift: this file said "30 days" while the deployment kept records
# for however long CHAT_LOG_RETENTION_DAYS happened to say. Reading the setting
# means changing the setting is what breaks the build, which is the point.
REQUIRED = [
    (re.compile(r"(?i)\bindependent\b"), "states the project is independent"),
    (re.compile(r"(?i)cloudflare"), "names the actual model host"),
    (re.compile(r"(?i)limited use"), "carries the Chrome Limited Use statement"),
    (re.compile(r"(?i)\bsidePanel\b"), "lists the sidePanel permission"),
    (
        re.compile(rf"(?i)\b{settings.chat_log_retention_days} ?(days|يوم|أيام|ايام)\b"),
        f"states the actual retention period ({settings.chat_log_retention_days} days, "
        "from CHAT_LOG_RETENTION_DAYS)",
    ),
]

# What each logging mode obliges the student-facing documents to say, and what
# they must no longer say. `full` stores the student's words; a policy that still
# describes the other mode is not out of date, it is false.
LOGGING_CLAIMS = {
    "full": {
        "required": [
            (re.compile(r"(?i)text of your question"), "says the text IS stored"),
            (re.compile(r"(?i)\bmasked\b|\bmask(ing|ed)\b"), "says identifiers are masked"),
        ],
        "forbidden": [
            (re.compile(r"(?i)the text of your questions and answers is not stored"),
             "still claims the text is not stored, which is now false"),
            (re.compile(r"(?i)aggregate operational records only"),
             "still describes aggregate-only logging"),
            (re.compile(r"(?i)it is \*{0,2}off\*{0,2},? and turning it on"),
             "still says full logging is off"),
        ],
    },
    "aggregate": {
        "required": [
            (re.compile(r"(?i)not stored|aggregate"), "says the text is NOT stored"),
        ],
        "forbidden": [
            (re.compile(r"(?i)the text of your question(s)? and (of )?the answer is stored"),
             "claims the text is stored while the service runs aggregate-only"),
        ],
    },
}


_HTML_COMMENT = re.compile(r"<!--.*?-->", re.S)


def check_document(path: Path) -> int:
    # A comment is not a disclosure — a student never reads it. Stripping them
    # also lets the source explain *why* a claim is forbidden without tripping
    # the check that forbids it.
    text = _HTML_COMMENT.sub("", path.read_text(encoding="utf-8"))
    rel = path.relative_to(ROOT)
    errors = 0
    for pattern, why, exemption in FORBIDDEN:
        for match in pattern.finditer(text):
            window = text[max(0, match.start() - 200): match.end() + 200]
            if exemption and exemption.search(window):
                continue
            line = text[: match.start()].count("\n") + 1
            print(f"  ERROR {rel}:{line} {why}")
            errors += 1
    for pattern, why in REQUIRED:
        if not pattern.search(text):
            print(f"  ERROR {rel} does not state: {why}")
            errors += 1
    # The disclosure has to match the mode the service actually runs in.
    claims = LOGGING_CLAIMS.get(settings.chat_log_mode, {})
    for pattern, why in claims.get("required", []):
        if not pattern.search(text):
            print(f"  ERROR {rel} does not state: {why} "
                  f"(CHAT_LOG_MODE={settings.chat_log_mode})")
            errors += 1
    for pattern, why in claims.get("forbidden", []):
        if pattern.search(text):
            print(f"  ERROR {rel} {why} (CHAT_LOG_MODE={settings.chat_log_mode})")
            errors += 1
    if not errors:
        print(f"  {rel} OK")
    return errors


def check_matches_manifest() -> int:
    """Permissions in the manifest must be the ones the policy discloses."""
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    permissions = set(manifest.get("permissions", []))
    hosts = manifest.get("host_permissions", [])
    errors = 0

    for path in (HTML, MARKDOWN):
        text = path.read_text(encoding="utf-8")
        rel = path.relative_to(ROOT)
        for permission in permissions:
            if permission not in text:
                print(f"  ERROR {rel} does not disclose the {permission!r} permission")
                errors += 1
        for host in hosts:
            hostname = urlparse(host.replace("*", "")).hostname or host.strip("*/")
            if hostname and hostname not in text:
                print(f"  ERROR {rel} does not disclose backend host {hostname}")
                errors += 1
    if not errors:
        print("  disclosed permissions match the manifest")
    return errors


def check_portal_collects_no_name() -> int:
    """The name gate is gone and the portal sends no `user` field."""
    errors = 0
    if not PORTAL_SRC.is_dir():
        print("  note: portal source not present; skipped")
        return 0
    for path in PORTAL_SRC.rglob("*.ts*"):
        text = path.read_text(encoding="utf-8", errors="ignore")
        rel = path.relative_to(ROOT)
        if "NameGate" in text and "removed" not in text:
            print(f"  ERROR {rel} still renders a name gate")
            errors += 1
        if re.search(r"\buser:\s*(meta\.user|userName)", text):
            print(f"  ERROR {rel} still sends a name to the backend")
            errors += 1
    if not errors:
        print("  portal collects no name")
    return errors


# Claims the portal made about itself that the backend contradicts, and the
# invented record data it rendered to support them. Both are checked here rather
# than in the portal's own test suite because the contradiction is between two
# halves of the repo: JSX asserting a capability, and guardrails.py refusing it.
PORTAL_FORBIDDEN = [
    (re.compile(r"(?i)connected to your (?:academic )?record"),
     "claims the assistant is connected to the student's record"),
    (re.compile(r"(?i)(?:reviewing|checking|reading) your (?:academic )?record"),
     "claims to be reading the student's record"),
    (re.compile(r"متصل\s+بسجلك"), "claims to be connected to the student's record (ar)"),
    (re.compile(r"(?:أراجع|أقرأ|اطّلع على)\s+سجلك"),
     "claims to be reading the student's record (ar)"),
    (re.compile(r"(?i)\bties the answer to your (?:current )?record\b"),
     "claims answers are tied to the student's record"),
    # Invented record content. The product cannot know any of these, so a
    # literal in the UI layer can only have been made up.
    (re.compile(r"\b(?:COMP|ENCS|ENEE|MATH|PHYS)\s?\d{3,4}\b"),
     "hard-codes a course code as if it were the student's enrolment"),
    (re.compile(r"\d+\s*د\.أ"), "hard-codes a currency balance"),
    (re.compile(r"\b[0-4]\.\d{2}\s*/\s*4\.00\b"), "hard-codes a GPA"),
]


def check_portal_claims_only_what_it_does() -> int:
    """The portal may not describe a capability the guardrail refuses.

    The student portal shipped a dashboard of invented courses, a GPA, a 240 JD
    balance and a "Connected to your academic record" status line — over a
    backend that declines every personal-record question by design and says the
    limitation is permanent. Nothing in the build could notice, because the
    claims lived only in JSX.

    A file may quote a forbidden pattern while explaining that it was removed;
    lines that are comments are therefore exempt, which is what lets the
    tombstone files record what they used to contain.
    """
    errors = 0
    if not PORTAL_SRC.is_dir():
        print("  note: portal source not present; skipped")
        return 0
    for path in sorted(PORTAL_SRC.rglob("*.ts*")):
        rel = path.relative_to(ROOT)
        for number, line in enumerate(path.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
            stripped = line.lstrip()
            if stripped.startswith(("//", "*", "/*")):
                continue
            for pattern, description in PORTAL_FORBIDDEN:
                if pattern.search(line):
                    print(f"  ERROR {rel}:{number} {description}")
                    errors += 1
    if not errors:
        print("  portal describes only capabilities the backend has")
    return errors


def check_identity_is_consistent() -> int:
    """The system prompt and the store listing must agree on what this is."""
    from ritaj.generate import SYSTEM_PROMPT

    errors = 0
    lowered = SYSTEM_PROMPT.lower()
    if "independent" not in lowered:
        print("  ERROR the generation system prompt does not say the assistant "
              "is independent")
        errors += 1
    if re.search(r"the official birzeit", lowered):
        print("  ERROR the generation system prompt claims to be official")
        errors += 1
    if SUBMISSION.exists():
        listing = SUBMISSION.read_text(encoding="utf-8")
        if "independent" not in listing.lower():
            print("  ERROR the store listing does not say the project is independent")
            errors += 1
    if not errors:
        print("  system prompt and store listing agree: independent")
    return errors


def main() -> None:
    print("Privacy disclosure consistency\n")
    errors = check_document(HTML)
    errors += check_document(MARKDOWN)
    print("\nPermissions vs. manifest\n")
    errors += check_matches_manifest()
    print("\nPortal data collection\n")
    errors += check_portal_collects_no_name()
    print("\nPortal capability claims\n")
    errors += check_portal_claims_only_what_it_does()
    print("\nProduct identity\n")
    errors += check_identity_is_consistent()

    print()
    if errors:
        sys.exit(f"FAILED: {errors} disclosure problem(s).")
    print("OK — disclosures match the code.")


if __name__ == "__main__":
    main()
