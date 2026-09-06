#!/usr/bin/env python3
"""CI gate: the two clients enforce the same URL policy, and the server agrees.

Three implementations of the same rules exist on purpose:

  * `src/ritaj/navigation.py` + `src/ritaj/source_policy.py` — the server.
  * `chrome-extension/navigation.js` + `links.js` — the extension, which is what
    actually calls `chrome.tabs.create()`.
  * `ritaj-student-portal/src/api/policy.ts` — the portal, which is what
    actually sets `a.href` and renders the navigation button.

They are duplicated because a client that reads its allowlist from the response
it is checking is not checking anything. That duplication only buys safety while
the copies agree, and copies drift silently — a rule gets tightened in one file
during an incident and the other keeps admitting what it always did. This gate
is what makes drift loud.

Four comparisons:

  1. **Citation hosts.** Both clients must admit exactly the host the source
     policy lets into the corpus. Wider means a compromised backend can render a
     link no approved record could have produced; narrower means a real citation
     is silently dropped.
  2. **Navigation paths.** Both clients must declare exactly the paths in
     `data/navigation.yaml` — including the disabled rows, which is why they are
     kept declared rather than deleted.
  3. **Rejection reasons.** The set of reasons each rule can return must match
     between the two clients. This is the check that catches a *missing rule*:
     drop the traversal check from one side and its reason string goes with it.
  4. **Separation.** Neither client may collapse the citation policy and the
     navigation policy into one allowlist. They answer different questions —
     "may this be rendered as a link?" versus "may a tab be opened here?" — and
     merging them grants the second on the strength of the first.

Exit 0 = the clients agree. Exit 1 = a human has to look.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from ritaj import navigation, source_policy  # noqa: E402

EXT = ROOT / "chrome-extension"
PORTAL_POLICY = ROOT / "ritaj-student-portal" / "src" / "api" / "policy.ts"

# Reasons that exist in only one implementation for a defensible structural
# reason, rather than because a rule is missing.
#
# `path ... is not registered` and `query parameter ... is not permitted` are
# navigation-only by design: the citation policy has no finite path set. They
# are compared within navigation, not across the two policies.
_TEMPLATE = re.compile(r"\$\{[^}]*\}")


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _set_literal(source: str, name: str) -> set[str] | None:
    """The string entries of `const NAME = new Set([...])`."""
    match = re.search(rf"{name}\s*=\s*new Set\(\[(.*?)\]\)", source, re.S)
    if not match:
        return None
    return set(re.findall(r"'([^']+)'", match.group(1)))


def _reasons(source: str, function: str) -> set[str]:
    """Every literal string a function can `return` as a rejection reason.

    Template placeholders are normalized away, so `protocol ${url.protocol}` and
    `protocol ${u.protocol}` compare equal — the rule is the same even when the
    variable name is not.
    """
    start = source.find(f"function {function}(")
    if start == -1:
        return set()
    # Cut at the next top-level `function ` / `export function `, which is where
    # this one ends in both files' style.
    rest = source[start + 1:]
    end = rest.find("\nexport function ")
    body = rest if end == -1 else rest[:end]
    out: set[str] = set()
    for literal in re.findall(r"return\s+'([^']*)'", body):
        out.add(literal)
    for literal in re.findall(r"return\s+`([^`]*)`", body):
        out.add(_TEMPLATE.sub("*", literal).strip())
    out.discard("")
    return out


def check_citation_hosts() -> int:
    expected = {source_policy.ALLOWED_HOST}
    extension = _set_literal(_read(EXT / "links.js"), "OFFICIAL_HOSTS")
    portal = _set_literal(_read(PORTAL_POLICY), "OFFICIAL_HOSTS")
    errors = 0
    for name, found in (("extension", extension), ("portal", portal)):
        if found is None:
            print(f"  ERROR could not find OFFICIAL_HOSTS in the {name} policy")
            errors += 1
            continue
        # The portal writes `new Set([CORPUS_HOST])`, so an empty literal set is
        # legitimate there only if the constant resolves to the same host.
        if not found and name == "portal":
            found = set(re.findall(r"CORPUS_HOST\s*=\s*'([^']+)'", _read(PORTAL_POLICY)))
        if found != expected:
            print(f"  ERROR {name} admits citations on {sorted(found)}, "
                  f"the source policy admits {sorted(expected)}")
            errors += 1
    if not errors:
        print(f"  citation hosts OK — both clients admit exactly {sorted(expected)}")
    return errors


def check_navigation_paths() -> int:
    """Every DECLARED path, including the disabled rows.

    Disabled actions are kept in the registry precisely so their path stays
    declared: enabling one then becomes a single reviewed edit instead of a
    change to three allowlists under time pressure.
    """
    import yaml  # noqa: PLC0415

    declared = set()
    for record in yaml.safe_load(_read(ROOT / "data" / "navigation.yaml")) or []:
        if not isinstance(record, dict):
            continue
        path = urlparse(record.get("destination", "")).path or "/"
        declared.add(path.rstrip("/") or "/")

    extension = _set_literal(_read(EXT / "navigation.js"), "ALLOWED_PATHS")
    portal = _set_literal(_read(PORTAL_POLICY), "ALLOWED_PATHS")
    errors = 0
    for name, found in (("extension", extension), ("portal", portal)):
        if found is None:
            print(f"  ERROR could not find ALLOWED_PATHS in the {name} policy")
            errors += 1
            continue
        for path in sorted(declared - found):
            print(f"  ERROR {name} does not declare {path!r}, which the registry does")
            errors += 1
        for path in sorted(found - declared):
            print(f"  ERROR {name} declares {path!r}, which the registry does not")
            errors += 1
    if not errors:
        print(f"  navigation paths OK — both clients declare {len(declared)} registry path(s)")
    return errors


def check_rule_parity() -> int:
    """The reason sets must match, which is how a MISSING rule is caught."""
    ext_links = _read(EXT / "links.js")
    ext_nav = _read(EXT / "navigation.js")
    portal = _read(PORTAL_POLICY)

    # The portal factors the shape checks into shapeProblem(); the extension
    # repeats them in each function. Compare unions, so the factoring is allowed
    # and a dropped rule is not.
    portal_shape = _reasons(portal, "shapeProblem")
    pairs = [
        ("citation", _reasons(ext_links, "sourceLinkProblem"),
         portal_shape | _reasons(portal, "sourceLinkProblem")),
        ("navigation", _reasons(ext_nav, "destinationProblem"),
         portal_shape | _reasons(portal, "destinationProblem")),
    ]
    errors = 0
    for policy, extension, portal_reasons in pairs:
        if not extension:
            print(f"  ERROR could not read the extension's {policy} rules")
            errors += 1
            continue
        for reason in sorted(extension - portal_reasons):
            print(f"  ERROR the portal's {policy} policy is missing the rule "
                  f"that returns {reason!r}")
            errors += 1
        for reason in sorted(portal_reasons - extension):
            print(f"  ERROR the extension's {policy} policy is missing the rule "
                  f"that returns {reason!r}")
            errors += 1
        if not (extension ^ portal_reasons):
            print(f"  {policy} rules OK — {len(extension)} rejection reason(s), "
                  "identical on both clients")
    return errors


def check_policies_stay_separate() -> int:
    """Neither client may answer both questions from one allowlist."""
    errors = 0
    portal = _read(PORTAL_POLICY)
    for name, source in (("extension", _read(EXT / "links.js")), ("portal", portal)):
        if "ALLOWED_PATHS" in source and "OFFICIAL_HOSTS" in source and name == "extension":
            print("  ERROR the extension's citation policy now consults the "
                  "navigation path allowlist — the two must stay separate")
            errors += 1
    # In the portal both live in one file, so the check is that the citation
    # function does not consult the path set.
    citation_body = portal[portal.find("export function sourceLinkProblem"):
                           portal.find("export function destinationProblem")]
    if "ALLOWED_PATHS" in citation_body:
        print("  ERROR the portal's citation policy consults ALLOWED_PATHS — a "
              "citation is not a destination")
        errors += 1
    if not errors:
        print("  separation OK — citations and destinations are judged apart")
    return errors


def check_server_agrees() -> int:
    """The server must refuse everything the clients refuse, on the same host."""
    errors = 0
    if navigation.ALLOWED_HOST != source_policy.ALLOWED_HOST:
        print(f"  ERROR the server's navigation host ({navigation.ALLOWED_HOST}) and "
              f"corpus host ({source_policy.ALLOWED_HOST}) disagree")
        errors += 1
    hostile = [
        "https://www.birzeit.edu/en/admissions",
        "https://ritaj.birzeit.edu.attacker.test/reg/",
        "https://evil-ritaj.birzeit.edu/reg/",
        "http://ritaj.birzeit.edu/reg/",
        "https://ritaj.birzeit.edu:8443/reg/",
        "https://user:pw@ritaj.birzeit.edu/reg/",
        "javascript:alert(1)",
    ]
    for url in hostile:
        if navigation.validate_destination(url) is not None:
            print(f"  ERROR the server would open {url!r}")
            errors += 1
        if source_policy.check_url(url) is None:
            print(f"  ERROR the server would admit {url!r} as a canonical URL")
            errors += 1
    if not errors:
        print(f"  server OK — one host ({source_policy.ALLOWED_HOST}), "
              f"{len(hostile)} hostile URLs refused by both server policies")
    return errors


def main() -> None:
    print("Citation host parity\n")
    errors = check_citation_hosts()
    print("\nNavigation path parity\n")
    errors += check_navigation_paths()
    print("\nRule parity (a missing rule shows up as a missing reason)\n")
    errors += check_rule_parity()
    print("\nPolicy separation\n")
    errors += check_policies_stay_separate()
    print("\nServer agreement\n")
    errors += check_server_agrees()
    print()
    if errors:
        sys.exit(f"FAILED: {errors} parity problem(s).")
    print("OK — server, extension and portal enforce the same URL policy.")


if __name__ == "__main__":
    main()
