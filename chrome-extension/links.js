// Independent SOURCE-LINK validation — a second, deliberately different policy.
//
// navigation.js answers "may the extension steer the browser here?" and its
// answer is exactly one host and five reviewed paths. This file answers a
// different question: "may the panel render this citation as a clickable link?"
//
// The two must not share an allowlist, because they do not share a threat.
// A navigation action is a URL the product *chose* and a student clicks once;
// a source link is a URL that arrives inside a response body, one per cited
// document, from a server that might be compromised, impersonated, or simply
// buggy. Until this file existed, renderLinks() assigned `a.href = url`
// straight from that body with no check at all — a backend that returned
// `javascript:` or a lookalike host got exactly what it asked for.
//
// The path allowlist that protects navigation cannot work here: an approved
// Ritaj record may cite any public page on the portal and there is no finite
// path set to enumerate. So the policy is host-exact plus a shape check, which
// is the strongest rule that still admits a real citation.
//
// Dependency-free and synchronous, like navigation.js, so a Chrome Web Store
// reviewer can read the whole rule in one sitting.

// Exact host only — compared with ===, never by suffix. Suffix matching is how
// `birzeit.edu.attacker.test` gets in, and it is the single most common way an
// allowlist like this fails.
//
// NARROWED 2026-08-25 (QA remediation, Phase 1). This set used to hold four
// hosts — `www.birzeit.edu`, bare `birzeit.edu` and `koha.birzeit.edu` as well
// — because the withdrawn `data/links.yaml` cited pages across the public
// university site. That map is gone: citations are now built from the cited
// chunk's own metadata, and the source policy admits exactly one host into the
// corpus (`ritaj.birzeit.edu`, https, exact match). A citation on any other
// host therefore cannot have come from an approved record, whatever a response
// body claims, so the client refuses it.
//
// This is still a SEPARATE policy from navigation.js, and must stay separate:
// this one answers "may the panel render this citation as a link?" and admits
// any public page on the Ritaj host; navigation.js answers "may the extension
// open a tab here?" and admits only the reviewed paths. Same host today, two
// different questions — links.test.mjs fails first if anyone merges them.
const OFFICIAL_HOSTS = new Set([
  'ritaj.birzeit.edu',
])

const ALLOWED_PROTOCOL = 'https:'
const MAX_URL_LENGTH = 500

/**
 * Why `rawUrl` may not be rendered as a source link, or null if it may be.
 *
 * Returns the reason rather than a boolean so a rejection can be logged locally
 * without re-deriving which rule fired — the same contract as
 * navigation.destinationProblem, so the two read alike at the call site.
 */
export function sourceLinkProblem(rawUrl) {
  if (typeof rawUrl !== 'string' || rawUrl.length === 0) return 'empty'
  if (rawUrl.length > MAX_URL_LENGTH) return 'too long'
  // Whitespace and backslashes let a URL be re-parsed differently by whatever
  // reads it next (the browser, a logger, a copy-paste into a terminal).
  // Reject rather than normalise: normalising picks one of the readings and
  // the attacker was relying on the other.
  if (/[\s\\]/.test(rawUrl)) return 'contains whitespace or a backslash'
  // C0/C1 control characters, plus the bidirectional overrides that make a URL
  // *render* as one string while it *resolves* to another. Written as \u
  // escapes, not literal bytes, so the rule survives a copy-paste or an editor
  // that strips unprintables.
  // eslint-disable-next-line no-control-regex
  if (/[\u0000-\u001f\u007f\u202a-\u202e\u2066-\u2069]/.test(rawUrl)) {
    return 'contains control or bidirectional-override characters'
  }
  // "//host/path" inherits the current scheme — a classic host-smuggling shape.
  if (rawUrl.startsWith('//')) return 'scheme-relative'
  // Traversal has to be judged on the RAW string. `new URL()` resolves `..`
  // segments during parsing, so `/en/../../etc/passwd` arrives at `.pathname`
  // already flattened to `/etc/passwd` and a check on the parsed path can never
  // fire. (navigation.js had exactly that dead check; its path allowlist was
  // catching the case by accident.) `%2e` is the encoded dot that smuggles the
  // same segment past a naive literal match.
  if (/(^|\/)\.\.?(\/|$)/.test(rawUrl.replace(/^https?:\/\/[^/]*/i, ''))) {
    return 'path traversal'
  }
  if (/%2e/i.test(rawUrl)) return 'encoded dot in path'

  let url
  try {
    url = new URL(rawUrl)
  } catch {
    return 'unparseable'
  }

  if (url.protocol !== ALLOWED_PROTOCOL) return `protocol ${url.protocol}`
  // hostname (not host) excludes the port. Lowercased then compared exactly, so
  // sibling subdomains, suffix tricks and punycode homoglyphs all fail: the URL
  // parser has already converted a Unicode homoglyph to its xn-- form by here,
  // and that form is not in the set.
  if (!OFFICIAL_HOSTS.has(url.hostname.toLowerCase())) return `host ${url.hostname}`
  if (url.port && url.port !== '443') return `port ${url.port}`
  if (url.username || url.password) return 'embedded credentials'
  // A citation is an approved record's `canonical_url`, which the source policy
  // requires to be a bare page address. A query or fragment arriving in a
  // response body is therefore not something this product produced, so there is
  // no reason to follow it.
  if (url.search) return 'query string'
  if (url.hash) return 'fragment'

  return null
}

export function isOfficialSourceLink(rawUrl) {
  return sourceLinkProblem(rawUrl) === null
}

/**
 * Normalize one {label, url} citation, or null if it must not be rendered.
 *
 * A rejected link is dropped entirely rather than shown inert. A greyed-out
 * "source" tells a student the answer had a citation the panel would not open,
 * which is both alarming and useless; showing nothing is honest, because from
 * the student's point of view that citation did not survive review.
 */
export function validateLink(entry) {
  if (!entry || typeof entry !== 'object') return null
  const problem = sourceLinkProblem(entry.url)
  if (problem !== null) {
    // Local diagnostic only: no URL body, no message content, nothing leaves
    // the machine. It exists so a reviewer can confirm the check ran.
    console.warn('[ritaj] source link rejected:', problem)
    return null
  }
  const label = typeof entry.label === 'string' ? entry.label.trim() : ''
  if (!label) return null
  return { label: label.slice(0, 120), url: entry.url }
}

/** Validate a list of citations, dropping every entry that fails. */
export function validateLinks(entries) {
  if (!Array.isArray(entries)) return []
  const out = []
  const seen = new Set()
  for (const entry of entries) {
    const link = validateLink(entry)
    if (!link || seen.has(link.url)) continue
    seen.add(link.url)
    out.push(link)
  }
  return out
}

/**
 * Keep only the sources whose page this panel would be willing to link to.
 *
 * A source row is evidence. It is not clickable, which is exactly why it was
 * easy to overlook: a compromised or impersonated backend could put any host it
 * liked under an answer and have the panel render it as the page the claim came
 * from. Nothing would open, and the student would still have been shown a
 * citation that failed every check a citation is supposed to pass.
 *
 * The URL is optional — a development chunk has none — but a URL that is
 * present must survive the citation policy, or the whole row is dropped.
 */
export function validateSources(entries) {
  if (!Array.isArray(entries)) return []
  const out = []
  for (const entry of entries) {
    if (!entry || typeof entry !== 'object') continue
    const url = typeof entry.url === 'string' ? entry.url : ''
    if (url && sourceLinkProblem(url) !== null) {
      console.warn('[ritaj] source rejected:', sourceLinkProblem(url))
      continue
    }
    const title = typeof entry.title === 'string' ? entry.title.trim() : ''
    const source = typeof entry.source === 'string' ? entry.source.trim() : ''
    if (!title && !source && !url) continue
    out.push({
      title: (title || source || url).slice(0, 160),
      url: url || '',
      as_of: typeof entry.as_of === 'string' ? entry.as_of.slice(0, 10) : '',
      stale: entry.stale === true,
    })
  }
  return out
}

// Backend-hosted images an answer may attach — today, the two team photos on the
// "who made this?" credit.
//
// These get a policy of their own, and a much narrower one than a citation.
// A citation is a link a student chooses to follow; an <img> src is fetched by
// the browser the instant it renders, with no click and no warning. A response
// body that could put an arbitrary host there would get the panel to announce
// each viewer's IP address to that host on sight — a tracking pixel, served
// through our own UI. Nothing about "it arrived over TLS from our backend"
// prevents that if the backend is impersonated or compromised.
//
// So the rule is not "a host we like". It is: a ROOT-RELATIVE path under
// /static/, resolved against our own BASE_URL. An absolute URL is refused
// outright, however friendly it looks — there is no reason for the server to
// send one, so one arriving means something is wrong.
const IMAGE_PATH = /^\/static\/[A-Za-z0-9._\/-]{1,120}\.(?:jpg|jpeg|png|webp|svg)$/i

/** Why `rawPath` may not be rendered as an image, or null if it may be. */
export function imagePathProblem(rawPath) {
  if (typeof rawPath !== 'string' || rawPath.length === 0) return 'empty'
  if (/^[a-z][a-z0-9+.-]*:/i.test(rawPath)) return 'absolute URL, not a backend path'
  if (rawPath.startsWith('//')) return 'scheme-relative'
  if (/[\s\\]/.test(rawPath)) return 'contains whitespace or a backslash'
  // eslint-disable-next-line no-control-regex
  if (/[\u0000-\u001f\u007f\u202a-\u202e\u2066-\u2069]/.test(rawPath)) {
    return 'contains control or bidirectional-override characters'
  }
  if (/(^|\/)\.\.?(\/|$)/.test(rawPath)) return 'path traversal'
  if (/%2e/i.test(rawPath)) return 'encoded dot in path'
  if (!IMAGE_PATH.test(rawPath)) return 'not a /static/ image path'
  return null
}

/**
 * Resolve the credit photos against `baseUrl`, dropping anything that fails.
 *
 * Returns absolute URLs because the panel runs on `chrome-extension://<id>`,
 * where a root-relative `/static/...` would resolve to a file inside the
 * extension that does not exist — which is why these photos silently never
 * appeared in the side panel even though the server always sent them.
 */
export function validateImages(entries, baseUrl) {
  if (!Array.isArray(entries)) return []
  const out = []
  const seen = new Set()
  for (const entry of entries) {
    if (!entry || typeof entry !== 'object') continue
    const problem = imagePathProblem(entry.url)
    if (problem !== null) {
      console.warn('[ritaj] image rejected:', problem)
      continue
    }
    if (seen.has(entry.url)) continue
    seen.add(entry.url)
    const caption = typeof entry.caption === 'string' ? entry.caption.trim().slice(0, 120) : ''
    out.push({ url: `${baseUrl}${entry.url}`, caption })
  }
  return out.slice(0, 4)
}
