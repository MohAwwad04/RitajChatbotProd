# Chrome Web Store submission — everything pre-filled

Every field the developer console asks for, ready to copy-paste. The only two
things this folder can't contain are your Google account and the $5 fee.

**Updated 11 Oct 2026 for v1.5.4.** The extension uses a compact toolbar popup,
reviewed menu routes in Qdrant, and Ollama on the backend.

## 0. What's already prepared

| Requirement | Where it is |
|---|---|
| Upload package | build from the release tag (see §7), not from the working tree |
| Store icon 128×128 | inside the zip (`icons/icon128.png`) |
| Screenshots ×3 (1280×800) | `assets/shot1_en.png`, `shot2_ar.png`, `shot3_welcome.png` — captured from the current live popup |
| Small promo tile 440×280 (optional) | `assets/promo_tile.png` |
| Privacy policy — public URL | https://mohawwad04-ritaj-rag.hf.space/privacy |
| Summary (≤132 chars) | from `manifest.json` `description` |

> Captured on 10 Oct 2026 from the v1.5.2 popup connected to the running backend.
> v1.5.4 also aligns each Arabic reply right to left, independently of the interface language. The Store examples already show Arabic in the Arabic interface.
> Each image shows the actual 400×600 popup in a browser-rendered Store layout.
> The English and Arabic examples include reviewed click directions and an
> **Open …** button. The optional promo tile uses the same current branding.

## 1. Register (one time)

https://chrome.google.com/webstore/devconsole → sign in → pay the **$5**
one-time registration fee → verify the account email.

Use a **project address**, not a personal one: the store displays it publicly on
the listing. `ritaj.assistant.project@gmail.com` is used in the privacy policy;
keep them the same.

## 2. New item → upload

Upload the zip built from the release tag. The name, version, icon and summary
are read from the manifest automatically.

## 3. Store listing tab

- **Description** (paste both languages in one box):

```
Ask about the Ritaj portal in Arabic or English, and open the right Ritaj page — from Chrome's popup.

Ritaj Assistant is an independent, student-built helper for Birzeit University's Ritaj portal. It is not an official Birzeit service and is not endorsed by the university.

Ask where to find course registration, your schedule, grades, the academic calendar, or another Ritaj page. The assistant gives short click directions in Arabic or English.

✓ ROUTED — known answers use reviewed Ritaj menu paths and destination URLs. If the exact path is unknown, the assistant points to the Site Map.
✓ NAVIGABLE — answers offer an Open button for a reviewed ritaj.birzeit.edu page. It opens only after you press it.
✓ QUICK TO OPEN — click the toolbar icon for a compact chat popup; history stays on your device between openings.

What it cannot do: it cannot see your account, grades, schedule or balance, and it cannot register, drop, pay or submit anything for you. It never reads the page you are on.

Switch Arabic ⇄ English with one tap (ع / EN). Clear your stored history anytime with 🗑.

Information may change — the linked Ritaj page is authoritative.

—————

مساعد ريتاج — اسأل عن بوابة ريتاج بالعربية أو الإنجليزية، وافتح الصفحة المناسبة، من النافذة المنبثقة في كروم.

مساعد ريتاج مشروع طلابي مستقل، وليس خدمة رسمية من جامعة بيرزيت ولا معتمداً منها.

اسأل عن مكان تسجيل المساقات أو الجدول أو العلامات أو التقويم الأكاديمي أو أي صفحة أخرى في ريتاج. يعطيك المساعد خطوات قصيرة بالعربية أو الإنجليزية.

✓ بخطوات واضحة: تعتمد المسارات المعروفة على قوائم ريتاج التي تمت مراجعتها. وإذا لم يُعرف المسار المحدد، يرشدك إلى خريطة الموقع.
✓ مع زر لفتح صفحة ريتاج المناسبة (مثل "فتح تسجيل المساقات") — ولا تُفتح إلا بضغطك.
✓ في نافذة منبثقة صغيرة، مع حفظ المحادثة على جهازك بين مرات الفتح.

ما لا يستطيعه: لا يرى حسابك ولا علاماتك ولا جدولك ولا رصيدك، ولا يستطيع التسجيل أو الحذف أو الدفع أو إرسال أي طلب نيابةً عنك، ولا يقرأ الصفحة التي تتصفحها.

بدّل بين العربية والإنجليزية بلمسة (ع / EN)، وامسح محادثاتك المحفوظة بزر 🗑.

قد تتغير المعلومات — صفحة ريتاج المرتبطة هي المرجع.
```

- **Category:** Education
- **Language:** English (Arabic text is included in the description above)
- **Screenshots:** upload the three current images in `assets/` — see §0.
- **Homepage URL (optional):** https://mohawwad04-ritaj-rag.hf.space

### Claims deliberately removed from the old listing

| Old copy | Why it's gone |
|---|---|
| "✓ PRIVATE — no account, no sign-in, no tracking" | The server keeps aggregate operational records. "No tracking" overstates it. |
| "خصوصية كاملة" ("complete privacy") | Same, and stronger in Arabic. |
| "full-screen portal" | The current interface is a compact popup. |
| "button to the official page" | The linked page is a reviewed Ritaj page; "official" implied university endorsement. |
| "anything Birzeit" / factual fee and grade claims | The approved corpus contains Ritaj routes, not account facts or fee rules. |

## 4. Privacy tab

- **Single purpose description:**

```
Answers user-typed questions about Birzeit University's Ritaj student portal by sending the question to the project's own backend, displaying a cited answer, and — when the user presses a button — opening a reviewed ritaj.birzeit.edu page in a tab.
```

- **Permission justifications:**

```
storage — Stores the user's chat history and language preference locally (chrome.storage.local), capped at 40 turns, so the conversation survives closing and reopening the popup. It is never synced and recent conversation turns accompany the user's next question. The user can erase it with the Clear history button. The popup needs no separate permission.

Host permission (https://mohawwad04-ritaj-rag.hf.space/*) — This is the extension's own backend, and the only host it contacts. Each typed question, plus up to the last 8 turns of the same conversation, a random session id and the question's detected language, is sent to it for an answer. No page data of any kind is sent.
```

- **Why no `tabs` permission:** the extension opens tabs with `chrome.tabs.create`
  / `chrome.tabs.update`, which Chrome does not gate behind the `tabs`
  permission. `tabs` would additionally expose tab URLs and titles, which the
  extension does not use and the privacy policy says it does not collect.
- **Why no host permission on ritaj.birzeit.edu:** the extension *navigates* to
  Ritaj pages but never reads them. Host access would grant reading.
- **Remote code:** No. All JS is packaged (MV3, ES modules, no CDN).
- **Data usage → what is collected:** tick **Personal communications** only
  (the chat messages the user types). Not: location, health, financial,
  authentication, personal identifiers, web history, user activity.
- **Certifications:** tick all three (no sale of data; no use or transfer
  unrelated to the single purpose; no use for creditworthiness/lending).
- **Privacy policy URL:**

```
https://mohawwad04-ritaj-rag.hf.space/privacy
```

  Must be live before submitting — the reviewer will open it. It is served by
  the backend, so it requires a successful deploy first.

## 5. Distribution tab

- **Visibility:** start with **Unlisted** for the closed pilot (roadmap Phase 10
  stages 1–2), then Public for the limited rollout.
- **Distribution:** all regions.
- **Pricing:** Free.

## 6. Before you submit — check these

- [ ] `python scripts/check_extension.py` passes (minimal permissions, allowlist parity)
- [ ] `python scripts/check_privacy.py` passes (disclosures match the code)
- [ ] `python scripts/check_navigation.py` passes
- [ ] The privacy policy URL loads publicly
- [ ] Screenshots show the current compact popup
- [ ] The listing does not claim the product is official, private, or always correct
- [ ] Backend is deployed and `/ready` is healthy — a reviewer who types a
      question and gets an error will reject the listing

## 7. Building the package (from a tag, not the working tree)

```bash
git checkout vX.Y.Z
python scripts/package_extension.py --verify      # refuses a dirty tree
python scripts/release_manifest.py -o release/manifest.json   # records the checksum
```

A `zip -r` one-liner produces a *different archive every run* — zip records
mtimes — so the checksum in the release manifest would mean nothing, and two
people building the same tag could not compare results. The script sorts
entries, fixes timestamps and permissions, and `--verify` builds twice to prove
the output is byte-identical.

It uses an **allowlist** of runtime files rather than an exclusion list, so a
test file or store draft added later is excluded by default instead of shipping
because nobody updated a pattern.

Verify the package before submitting — the artifact, not the source directory:

```bash
python scripts/check_extension.py                 # incl. package completeness
python scripts/secret_inventory.py --scan-only    # scans the built ZIP too
unzip -q ritaj-assistant-extension.zip -d /tmp/pkg
node scripts/e2e_extension.mjs /tmp/pkg           # 26 checks in real Chromium
```

Run the E2E against the **unzipped package**, not `chrome-extension/`. Those are
not the same directory, and the difference is exactly what shipped broken on
2026-08-20: the source tree loaded fine, the archive was missing four modules
`sidepanel.js` imports, and every check that read the source directory passed.

## 8. Updating later

1. Bump `"version"` in `manifest.json` and add a `## <version>` section to
   `chrome-extension/CHANGELOG.md`. **Both, every time.** `check_extension.py`
   fails without the section, and fails again if that version is already in the
   release ledger with different contents — which is what went wrong with
   `1.2.0`, a version string that ended up covering five different builds.
2. Commit and tag, then rebuild and record:

   ```bash
   python scripts/package_extension.py --verify
   python scripts/record_extension_release.py            # status: built
   python scripts/release_manifest.py -o release/manifest.json
   ```
3. Verify the **artifact**, not the source directory (§6), then: dev console →
   the item → Package → upload → submit.
4. When the review lands, close the loop so the ledger says what is actually
   live:

   ```bash
   python scripts/record_extension_release.py --status submitted
   python scripts/record_extension_release.py --published 2026-09-10
   ```

   The first time you submit, record the item id too — it is the only thing that
   ties this repo to the store listing:
   `python scripts/record_extension_release.py --store-item-id <id>`

If the backend URL changes: update `config.js`, `host_permissions` in
`manifest.json`, the justification above, **and** both privacy documents.

## What changed in v1.1.0

- Popup → side panel (`sidePanel` permission added, `default_popup` removed).
- Navigation actions to reviewed `ritaj.birzeit.edu` pages, user-confirmed.
- Model host changed from Groq to Cloudflare Workers AI (disclosed in §2 of the
  privacy policy).
- The web portal no longer asks for the student's name.
- Listing copy corrected: no "complete privacy", no "official", no promise of
  fee/grade answers the approved corpus does not contain.
