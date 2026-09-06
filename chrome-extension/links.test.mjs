// Source-link validation — run with `node --test chrome-extension/`.
//
// Deliberately a separate suite from navigation.test.mjs, because the two
// policies differ and a shared fixture list would hide that. The clearest
// evidence they are genuinely independent is the pair of cases at the bottom:
// a URL that navigation accepts and links reject, and one that links accept
// and navigation rejects. If a future refactor ever merges the allowlists,
// those two tests fail first.

import assert from 'node:assert/strict'
import { test } from 'node:test'

import { imagePathProblem, isOfficialSourceLink, sourceLinkProblem, validateImages, validateLink, validateLinks, validateSources } from './links.js'
import { destinationProblem } from './navigation.js'

// Every entry is written against the ONE host citations may use. The set was
// four hosts wide until 2026-08-25, sized for the withdrawn data/links.yaml
// map; it is now exactly the host the source policy admits into the corpus, so
// the other Birzeit hosts appear here as things to REJECT.
const HOSTILE = [
  ['javascript:alert(document.cookie)', 'script scheme'],
  ['javascript:void(0)', 'script scheme, benign-looking'],
  ['data:text/html,<script>alert(1)</script>', 'data scheme'],
  ['vbscript:msgbox(1)', 'vbscript scheme'],
  ['file:///etc/passwd', 'file scheme'],
  ['blob:https://www.birzeit.edu/1234', 'blob scheme'],
  ['http://www.birzeit.edu/en/admissions', 'not https'],
  ['//www.birzeit.edu/en/admissions', 'scheme-relative'],
  ['https://attacker.test/en/admissions', 'off-domain'],
  ['https://birzeit.edu.attacker.test/', 'suffix trick'],
  ['https://www.birzeit.edu.attacker.test/', 'suffix trick with www'],
  ['https://attacker.test/www.birzeit.edu/en', 'host in path'],
  ['https://evil-ritaj.birzeit.edu/reg/', 'sibling subdomain'],
  ['https://notbirzeit.edu/', 'lookalike registrable domain'],
  ['https://user:pass@www.birzeit.edu/en', 'embedded credentials'],
  ['https://www.birzeit.edu@attacker.test/', 'userinfo confusion'],
  ['https://www.birzeit.edu:8443/en', 'non-standard port'],
  ['https://www.birzeit.edu/en/../../etc/passwd', 'path traversal'],
  ['https://xn--brzeit-5wa.edu/', 'punycode homoglyph'],
  ['https://www.birzeit.edu/en?next=https://attacker.test', 'query string'],
  ['https://www.birzeit.edu/en#javascript:alert(1)', 'fragment'],
  ['https://www.birzeit.edu\\@attacker.test/', 'backslash'],
  // Narrowed policy: no approved record can be cited from these, so a response
  // body offering one is not something this product produced.
  ['https://www.birzeit.edu/en/admissions', 'public university site, not the corpus host'],
  ['https://birzeit.edu/en/admissions', 'bare registrable domain'],
  ['https://koha.birzeit.edu/', 'library catalogue'],
  ['https://www.birzeit.edu/en ?x=1', 'whitespace'],
  ['https://www.birzeit.edu/\u202een.html', 'bidi override'],
  ['https://www.birzeit.edu/\u0000en', 'NUL byte'],
  ['', 'empty'],
  [null, 'null'],
  [undefined, 'undefined'],
  [42, 'number'],
  [{ url: 'https://www.birzeit.edu/en' }, 'not a string'],
]

test('every hostile source link is rejected', () => {
  for (const [url, why] of HOSTILE) {
    assert.notEqual(sourceLinkProblem(url), null, `should reject ${why}: ${url}`)
    assert.equal(isOfficialSourceLink(url), false, why)
  }
})

test('a citation on the corpus host is accepted, whatever its path', () => {
  // Citations come from an approved record's canonical_url, which the source
  // policy admits from exactly one host and any public path on it.
  for (const url of [
    'https://ritaj.birzeit.edu/academic-calendar',
    'https://ritaj.birzeit.edu/',
    'https://ritaj.birzeit.edu/users/recover-pwd/',
    'https://ritaj.birzeit.edu/university-laws/view-node',
    'https://ritaj.birzeit.edu/reg/instructions',
  ]) {
    assert.equal(sourceLinkProblem(url), null, `should accept ${url}`)
  }
})

test('host comparison is case-insensitive but exact', () => {
  assert.equal(sourceLinkProblem('https://Ritaj.Birzeit.EDU/reg/'), null)
  assert.notEqual(sourceLinkProblem('https://ritaj.birzeit.edu.evil.test/reg/'), null)
})

test('traversal is judged on the raw string, before the parser flattens it', () => {
  // There is no path allowlist here to catch traversal as a side effect, so
  // this check is load-bearing. `/en/../../etc/passwd` reaches `.pathname` as
  // `/etc/passwd`; only the raw string still shows what was written.
  assert.equal(sourceLinkProblem('https://ritaj.birzeit.edu/reg/../../etc/passwd'), 'path traversal')
  assert.equal(sourceLinkProblem('https://ritaj.birzeit.edu/a/../reg'), 'path traversal')
  assert.equal(sourceLinkProblem('https://ritaj.birzeit.edu/./reg'), 'path traversal')
  assert.equal(sourceLinkProblem('https://ritaj.birzeit.edu/%2e%2e/reg'), 'encoded dot in path')
  assert.equal(sourceLinkProblem('https://ritaj.birzeit.edu/reg'), null)
})

test('an over-long URL is rejected before parsing', () => {
  assert.equal(sourceLinkProblem(`https://ritaj.birzeit.edu/${'a'.repeat(600)}`), 'too long')
})

test('validateLink drops an entry with no usable label', () => {
  assert.equal(validateLink({ url: 'https://ritaj.birzeit.edu/reg/', label: '   ' }), null)
  assert.equal(validateLink({ url: 'https://ritaj.birzeit.edu/reg/' }), null)
  assert.equal(validateLink(null), null)
  assert.equal(validateLink('https://ritaj.birzeit.edu/reg/'), null)
})

test('validateLink truncates an over-long label rather than rendering it whole', () => {
  const link = validateLink({ url: 'https://ritaj.birzeit.edu/reg/', label: 'L'.repeat(400) })
  assert.equal(link.label.length, 120)
})

test('validateLinks drops bad entries, keeps good ones, and dedupes', () => {
  const out = validateLinks([
    { label: 'Registration', url: 'https://ritaj.birzeit.edu/reg/instructions' },
    { label: 'Phishing', url: 'https://attacker.test/en/admissions' },
    { label: 'Off the corpus host', url: 'https://www.birzeit.edu/en/admissions' },
    { label: 'Registration again', url: 'https://ritaj.birzeit.edu/reg/instructions' },
    { label: 'Calendar', url: 'https://ritaj.birzeit.edu/academic-calendar' },
    'not an object',
  ])
  assert.deepEqual(out, [
    { label: 'Registration', url: 'https://ritaj.birzeit.edu/reg/instructions' },
    { label: 'Calendar', url: 'https://ritaj.birzeit.edu/academic-calendar' },
  ])
})

test('validateLinks tolerates a non-array', () => {
  assert.deepEqual(validateLinks(null), [])
  assert.deepEqual(validateLinks({ label: 'x', url: 'https://ritaj.birzeit.edu/reg/' }), [])
})

test('validateSources drops a source row on a host no record can live on', () => {
  // Not clickable, and that is why it was easy to overlook: a source row still
  // lends an answer the authority of a citation.
  const out = validateSources([
    { title: 'Registration', url: 'https://ritaj.birzeit.edu/reg/instructions', as_of: '2026-08-01' },
    { title: 'Phishing', url: 'https://attacker.test/reg/' },
    { title: 'Off the corpus host', url: 'https://www.birzeit.edu/en/admissions' },
    'not an object',
  ])
  assert.deepEqual(out.map((s) => s.title), ['Registration'])
  assert.equal(out[0].as_of, '2026-08-01')
})

test('validateSources keeps a source with no URL at all', () => {
  // A development chunk built by the folder scan carries no canonical URL.
  const out = validateSources([{ title: 'Dev document', source: 'dev-doc' }])
  assert.equal(out.length, 1)
  assert.equal(out[0].url, '')
})

test('validateSources carries the staleness flag through', () => {
  const out = validateSources([
    { title: 'Calendar', url: 'https://ritaj.birzeit.edu/academic-calendar', stale: true },
  ])
  assert.equal(out[0].stale, true)
})

// --- Backend images: a third, narrower policy -------------------------------
//
// An <img> src is fetched the instant it renders, with no click. A response
// body that could put an arbitrary host there would announce every viewer's IP
// to that host — a tracking pixel served through our own UI.

const BASE = 'https://mohawwad04-ritaj-rag.hf.space'

test('the team photos resolve against the backend, not the extension origin', () => {
  // The panel runs on chrome-extension://<id>, where a root-relative
  // /static/team/awwad.jpg points at a file inside the extension that does not
  // exist. That is why these silently never appeared.
  const out = validateImages([
    { url: '/static/team/awwad.jpg', caption: 'محمدخير عواد · Mohammad Awwad' },
    { url: '/static/team/shamasneh.jpg', caption: 'محمد شماسنة · Mohammad Shamasneh' },
  ], BASE)
  assert.deepEqual(out, [
    { url: `${BASE}/static/team/awwad.jpg`, caption: 'محمدخير عواد · Mohammad Awwad' },
    { url: `${BASE}/static/team/shamasneh.jpg`, caption: 'محمد شماسنة · Mohammad Shamasneh' },
  ])
})

test('an absolute image URL is refused however friendly it looks', () => {
  // There is no reason for the server to send one, so one arriving means
  // something is wrong — including a URL on our own backend's host.
  for (const url of [
    'https://attacker.test/pixel.gif',
    'https://mohawwad04-ritaj-rag.hf.space/static/team/awwad.jpg',
    '//attacker.test/pixel.gif',
    'data:image/gif;base64,R0lGODlhAQABAAAAACw=',
    'javascript:alert(1)',
  ]) {
    assert.notEqual(imagePathProblem(url), null, url)
  }
  assert.deepEqual(validateImages([{ url: 'https://attacker.test/p.gif' }], BASE), [])
})

test('only /static/ image paths are admitted', () => {
  assert.equal(imagePathProblem('/static/team/awwad.jpg'), null)
  assert.equal(imagePathProblem('/other/team/awwad.jpg'), 'not a /static/ image path')
  assert.equal(imagePathProblem('/static/team/payload.exe'), 'not a /static/ image path')
  assert.equal(imagePathProblem('/static/../../etc/passwd'), 'path traversal')
  assert.equal(imagePathProblem('/static/%2e%2e/x.jpg'), 'encoded dot in path')
  assert.equal(imagePathProblem(''), 'empty')
  assert.equal(imagePathProblem(null), 'empty')
})

test('validateImages dedupes, caps, and tolerates junk', () => {
  const many = Array.from({ length: 9 }, (_, i) => ({ url: `/static/team/p${i}.jpg` }))
  assert.equal(validateImages(many, BASE).length, 4)
  assert.equal(validateImages([
    { url: '/static/team/awwad.jpg' },
    { url: '/static/team/awwad.jpg' },
  ], BASE).length, 1)
  assert.deepEqual(validateImages(null, BASE), [])
  assert.deepEqual(validateImages(['not an object'], BASE), [])
})

test('a caption is optional and is truncated rather than rendered whole', () => {
  const [plain] = validateImages([{ url: '/static/team/awwad.jpg' }], BASE)
  assert.equal(plain.caption, '')
  const [long] = validateImages([{ url: '/static/team/awwad.jpg', caption: 'x'.repeat(400) }], BASE)
  assert.equal(long.caption.length, 120)
})

// --- The two policies are independent, and these prove it -------------------

// Both policies now name the same single host, which makes it tempting to
// merge them. They still answer different questions — "may this be rendered as
// a citation?" admits any public page on that host, while "may a tab be opened
// here?" admits only the reviewed paths — and these two tests are what fail
// first if a future refactor collapses them into one allowlist.

test('a link the citation policy accepts is NOT a navigation destination', () => {
  // An approved record may be cited from any public Ritaj page. Opening a tab
  // there is a different authority, and it is granted per reviewed path only.
  const url = 'https://ritaj.birzeit.edu/university-laws/view-node'
  assert.equal(sourceLinkProblem(url), null)
  assert.notEqual(destinationProblem(url), null)
})

test('a destination the navigation policy accepts is NOT necessarily a link', () => {
  // The course browser carries ?term=, which navigation explicitly permits on
  // that action and the citation policy explicitly does not: a canonical_url in
  // the source manifest is a bare page address, so a query arriving in a
  // response body is not something this product produced.
  const url = 'https://ritaj.birzeit.edu/hemis/courses?term=fall2026'
  assert.equal(destinationProblem(url), null)
  assert.notEqual(sourceLinkProblem(url), null)
})
