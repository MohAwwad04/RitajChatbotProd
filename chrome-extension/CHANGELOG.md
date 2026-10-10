# Changelog — Ritaj Assistant (Chrome extension)

What each published version of the extension contains, so that "what is in the
store right now?" has an answer that does not require reading git.

It did not have one before 2026-09-06. The manifest said `1.3.0`, the only
archive on disk said `1.2.0`, **three different extension trees had been
committed under the string `1.2.0`**, and no file recorded whether any build had
been uploaded. Two mechanisms now stop that recurring, and both fail the build
rather than warn:

- `release/extension-releases.json` is the ledger of builds that left the repo —
  version, commit, checksum, and a content fingerprint independent of the zip.
  `scripts/check_extension.py` refuses to let one version string cover two
  different payloads, which is the specific thing that happened to `1.2.0`.
- Every version in `manifest.json` must have a section here before it can be
  packaged.

Dates are the date of the change, not of a store review.

---

## 1.5.4 — message direction follows reply language (2026-10-11)

- Arabic replies read right to left and sit on the right side of the popup, even when the interface is English. English replies stay left to right in an Arabic interface.
- Each saved message keeps its own direction after switching the interface language or reopening the popup. Streamed answers use the question language from their first token.

## 1.5.3 — reply language follows the question (2026-10-11)

- Arabic questions get Arabic directions and Open button copy even when the popup interface is English; English questions work the same way in an Arabic interface.
- Sends the detected question language to the backend for streamed answers. The backend also detects it independently, so older clients cannot force the wrong reply language through a stored UI preference.

## 1.5.2 — stable local popup test ID (2026-10-10)

- Includes the existing Chrome Web Store public key in the manifest, so an unpacked local copy has the same extension ID and can contact the allowlisted backend.
- Validates that the key derives the expected Store item ID before packaging.

## 1.5.1 — navigation precision and popup test release (2026-10-10)

- Adds reviewed Arabic and English phrasings for schedule, scholarship, and recommendation routes.
- Keeps the bundled offline route catalog in sync with the deployed server.

## 1.5.0 — navigation corpus test release (2026-10-09)

- Uses the verified 27-route RAG index on remote Qdrant.
- Answers with short Arabic or English click directions and a reviewed Open button.
- Adds common course-registration and calendar question phrasings.
- Keeps the 400×600 toolbar popup and server-side Ollama model.

## 1.4.0 — local review build (2026-10-08)

- Toolbar opens a 400×600 chat popup. Conversation remains in local storage.
- Added observed Ritaj site-map routes and click directions in Arabic and English.
- Corrected the Course Browser destination and constrained its `mode=CB` query.
- Navigation answers use the reviewed route catalog without waiting for the model.


## 1.3.1 — 2026-09-13

- Shorten the manifest description to 128 characters so Chrome Web Store
  accepts the package (maximum: 132 characters).
- Validate the store description limit during the extension check, before an
  upload reaches the dashboard.

## 1.3.0 — unreleased (in the working tree as of 2026-08-25)

**Not packaged, not submitted.** This is the version whose absence from the
store prompted the audit above.

- **The side panel is scoped to the tab it was opened in.**
  `side_panel.default_path` makes the panel global, so opening it once docked
  the assistant beside every tab in the window, email included. The toolbar
  click is now handled directly (`openPanelOnActionClick: false`, global panel
  `enabled: false`, then `setOptions` + `open` for that one tab id), which is
  what buys the moment in which the panel can be scoped. `tab.id` arrives with
  the click event, so this still needs no `tabs` permission.
- **Citation link validation rewritten** (`links.js`). The host set was sized
  for the withdrawn `data/links.yaml` map and admitted four Birzeit hosts; an
  approved record can only ever be cited from `ritaj.birzeit.edu`, so the extra
  three would have rendered a clickable link for a citation no approved source
  could have produced. `scripts/check_extension.py` now checks this set against
  `source_policy.ALLOWED_HOST` in both directions.
- Navigation destination validation hardened (`navigation.js`).
- Panel styling for the source and status rows (`sidepanel.css`).
- Privacy policy and store submission copy updated to match.

## 1.2.0 — 2026-08-20

Built from `a345d68` on 2026-08-20 at 12:45 UTC. Store status **unknown** — see
the ledger.

> **This package was incomplete and must not be submitted.** The packaging
> allowlist listed seven files and had not been updated for four modules added
> since: `actions.js`, `actions.generated.js`, `links.js`, `transport.js`.
> `sidepanel.js` imports all four, so the archive installs a side panel that
> fails on its first `import` and renders nothing. The archive was still
> well-formed, reproducible and correctly checksummed — none of which can
> detect a missing file, because an allowlist cannot know about what it does not
> name. Fixed in 1.3.0: `scripts/extension_bundle.py` computes the file set from
> the manifest's entry points and `package_extension.py` refuses to build when
> that set and the reviewed list disagree.

- **The page finder works with the backend unreachable** (`ea07e666`). The
  reviewed destination registry is bundled as `actions.generated.js` and kept in
  step with `data/navigation.yaml` by `scripts/sync_extension_actions.py`.
- **Ritaj green/gold panel** with a permanent page finder, a chat-status pill
  and the request id on errors (`c8b1fa86`).
- **Failures say why** — a refusal, a quota stop and an unreachable backend are
  now three different messages instead of one "couldn't reach the assistant"
  (`1853dcf5`).
- Four navigation destinations approved; `/hemis/courses` confirmed not to load
  and left disabled (`c82b6248`).

**Version hygiene note.** `1.2.0` was set in `ea07e666` and never bumped again,
while `c8b1fa86`, `c82b6248`, `1853dcf5`, `a345d68f` and `89508b71` all changed
packaged files afterwards. Anything installed as "1.2.0" is therefore one of
several different builds, and the version alone cannot tell you which. The
ledger check added in 1.3.0 makes that a build failure.

## 1.1.0 — 2026-08-04

- **Popup → side panel** (`1935a099`). A popup closes the instant the student
  clicks back into the Ritaj page — which is exactly when they are following the
  instructions it just gave them. Adds the `sidePanel` permission, removes
  `action.default_popup`, sets `minimum_chrome_version: 116`.
- **Navigation actions to reviewed `ritaj.birzeit.edu` destinations**, resolved
  from an id the server maps — never a URL the model produced — and
  re-validated in the extension before `chrome.tabs.create` (`5ebb41c6`).
- Model host changed from Groq to Cloudflare Workers AI, disclosed in §2 of the
  privacy policy (`32c9814a`).
- Listing copy corrected: no "complete privacy", no "official", and no promise
  of fee or grade answers the approved corpus does not contain.

## 1.0.0 — 2026-07-05

First Manifest V3 build (`0f22f444`): popup chat against the hosted backend,
Arabic and English, conversation kept in `chrome.storage.local`.
