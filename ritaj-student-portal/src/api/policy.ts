// Client-side URL policy for the portal — a second, independent check.
//
// The server validates every citation and every navigation destination
// (`src/ritaj/source_policy.py`, `src/ritaj/navigation.py`). The portal checks
// again anyway, for the two failures server-side validation cannot cover: a
// compromised or impersonated backend, and a bug that lets an unreviewed URL
// into a response body. Whatever actually opens a tab or renders a link has to
// do its own checking — "the server said it was fine" is not a security
// property when the server is the thing that might be wrong.
//
// This is a deliberate port of the Chrome extension's `links.js` and
// `navigation.js`, not a shared import: the extension ships to the Web Store as
// a self-contained, dependency-free bundle, and the portal is built by Vite.
// `scripts/check_client_parity.py` compares the two rule sets — hosts, paths
// and the full list of rejection reasons — and fails the build on drift. If a
// rule is added on one side only, that gate is what says so.
//
// TWO POLICIES, NOT ONE. They answer different questions and must stay apart:
//
//   sourceLinkProblem   may this be rendered as a clickable citation?
//                       → any public page on the corpus host.
//   destinationProblem  may a tab be opened here?
//                       → only the reviewed paths, with only their reviewed
//                         query keys.
//
// Same host today; different authority. Merging them would silently grant the
// second on the strength of the first.

const CORPUS_HOST = 'ritaj.birzeit.edu'
const ALLOWED_PROTOCOL = 'https:'
const MAX_URL_LENGTH = 500

// Exact hosts only, compared with ===. Suffix matching is how
// `birzeit.edu.attacker.test` gets in, and it is the single most common way an
// allowlist like this fails. One entry, because the source policy admits
// exactly one host into the corpus — so a citation on any other host cannot
// have come from an approved record, whatever the response claims.
const OFFICIAL_HOSTS = new Set([CORPUS_HOST])

// Mirrors data/navigation.yaml. Duplicated on purpose: an independent check
// that reads its allowlist from the response it is checking is not independent.
const ALLOWED_PATHS = new Set([
  '/',
  '/academic-calendar',
  '/acap/application',
  '/be1/academic/exam-reservations/all-hour-exams',
  '/be1/en/student/registration-e-documents/list-rfc-requests',
  '/be1/financial/student-aid/list-student-applications',
  '/bzu-msgs/boards',
  '/emergancy-phones',
  '/hemis-admin/final-exam/all-exams',
  '/hemis/bu/hierarchy',
  '/hemis/common/password-update',
  '/hemis/community-work/work-apply-form',
  '/library/user-docs-status',
  '/person-maintained/contact-info',
  '/reg',
  '/site-map',
  '/student/academic-msgs',
  '/student/fin-balance',
  '/student/final-schedule',
  '/student/forms/minor-diploma',
  '/student/forms/minor-diploma/minor',
  '/student/forms/recommendation',
  '/student/marks/grades-sheet',
  '/student/marks/term-summary',
  '/student/paid-work/student',
  '/student/plan',
  '/student/plan/advisory-sheet',
  '/student/schedule',
  '/student/scholarships/list-brother-scholarship',
  '/student/withdraw',
  '/suggestions',
  '/users',
  '/users/recover-pwd',
])

const SAFE_QUERY_KEYS: Record<string, Set<string>> = {
  '/hemis/bu/hierarchy': new Set(['mode']),
}

/** Shape checks every URL must pass, whatever it is for. */
function shapeProblem(rawUrl: unknown): string | null {
  if (typeof rawUrl !== 'string' || rawUrl.length === 0) return 'empty'
  if (rawUrl.length > MAX_URL_LENGTH) return 'too long'
  // Whitespace and backslashes let a URL be re-parsed differently by whatever
  // reads it next. Reject rather than normalise: normalising picks one of the
  // readings and the attacker was relying on the other.
  if (/[\s\\]/.test(rawUrl)) return 'contains whitespace or a backslash'
  // C0/C1 controls, plus the bidirectional overrides that make a URL *render*
  // as one string while it *resolves* to another. Written as \u escapes, not
  // literal bytes, so the rule survives a copy-paste or an editor that strips
  // unprintables.
  // eslint-disable-next-line no-control-regex
  if (/[\u0000-\u001f\u007f\u202a-\u202e\u2066-\u2069]/.test(rawUrl)) {
    return 'contains control or bidirectional-override characters'
  }
  // "//host/path" inherits the current scheme — a classic host-smuggling shape.
  if (rawUrl.startsWith('//')) return 'scheme-relative'
  // Traversal has to be judged on the RAW string. `new URL()` resolves `..`
  // during parsing, so `/reg/../../etc/passwd` reaches `.pathname` already
  // flattened to `/etc/passwd` and a check on the parsed path can never fire.
  if (/(^|\/)\.\.?(\/|$)/.test(rawUrl.replace(/^https?:\/\/[^/]*/i, ''))) {
    return 'path traversal'
  }
  if (/%2e/i.test(rawUrl)) return 'encoded dot in path'
  return null
}

/** Why `rawUrl` may not be rendered as a source link, or null if it may be. */
export function sourceLinkProblem(rawUrl: unknown): string | null {
  const shape = shapeProblem(rawUrl)
  if (shape !== null) return shape

  let url: URL
  try {
    url = new URL(rawUrl as string)
  } catch {
    return 'unparseable'
  }

  if (url.protocol !== ALLOWED_PROTOCOL) return `protocol ${url.protocol}`
  // hostname (not host) excludes the port. Lowercased then compared exactly, so
  // sibling subdomains, suffix tricks and punycode homoglyphs all fail: the URL
  // parser has already converted a Unicode homoglyph to its xn-- form by here.
  if (!OFFICIAL_HOSTS.has(url.hostname.toLowerCase())) return `host ${url.hostname}`
  if (url.port && url.port !== '443') return `port ${url.port}`
  if (url.username || url.password) return 'embedded credentials'
  // A canonical_url in the source manifest is a bare page address, so a query
  // or fragment arriving in a response body is not something we produced.
  if (url.search) return 'query string'
  if (url.hash) return 'fragment'
  return null
}

/** Why `rawUrl` may not be opened, or null if it may be. */
export function destinationProblem(rawUrl: unknown): string | null {
  const shape = shapeProblem(rawUrl)
  if (shape !== null) return shape

  let url: URL
  try {
    url = new URL(rawUrl as string)
  } catch {
    return 'unparseable'
  }

  if (url.protocol !== ALLOWED_PROTOCOL) return `protocol ${url.protocol}`
  if (url.hostname.toLowerCase() !== CORPUS_HOST) return `host ${url.hostname}`
  if (url.port && url.port !== '443') return `port ${url.port}`
  if (url.username || url.password) return 'embedded credentials'
  if (url.hash) return 'fragment'

  const path = url.pathname.length > 1 ? url.pathname.replace(/\/+$/, '') : '/'
  if (!ALLOWED_PATHS.has(path)) return `path ${path} is not registered`

  const safeKeys = SAFE_QUERY_KEYS[path] ?? new Set<string>()
  for (const key of url.searchParams.keys()) {
    if (!safeKeys.has(key)) return `query parameter ${key} is not permitted`
  }
  if (path === '/hemis/bu/hierarchy' &&
      (url.searchParams.getAll('mode').length !== 1 || url.searchParams.get('mode') !== 'CB')) {
    return 'fixed query mismatch'
  }
  return null
}

export type ValidatedLink = { label: string; url: string }

/**
 * Normalize one citation, or null if it must not be rendered.
 *
 * A rejected link is dropped entirely rather than shown inert. A greyed-out
 * "source" tells a student the answer had a citation the portal would not open,
 * which is both alarming and useless.
 */
export function validateLink(entry: unknown): ValidatedLink | null {
  if (!entry || typeof entry !== 'object') return null
  const candidate = entry as { label?: unknown; url?: unknown }
  if (sourceLinkProblem(candidate.url) !== null) return null
  const label = typeof candidate.label === 'string' ? candidate.label.trim() : ''
  if (!label) return null
  return { label: label.slice(0, 120), url: candidate.url as string }
}

/** Validate a list of citations, dropping every entry that fails, deduped. */
export function validateLinks(entries: unknown): ValidatedLink[] {
  if (!Array.isArray(entries)) return []
  const out: ValidatedLink[] = []
  const seen = new Set<string>()
  for (const entry of entries) {
    const link = validateLink(entry)
    if (!link || seen.has(link.url)) continue
    seen.add(link.url)
    out.push(link)
  }
  return out
}

export type ValidatedAction = {
  id: string
  label: string
  url: string
  authRequired: boolean
  requiresConfirmation: boolean
}

/**
 * Validate a `navigation` event's action before it is ever rendered.
 *
 * Returns a normalized action, or null — in which case the UI shows no button
 * at all. A rejected action is never shown as a disabled or broken control:
 * there is nothing useful for the student to do with it.
 */
export function validateAction(action: unknown): ValidatedAction | null {
  if (!action || typeof action !== 'object') return null
  const candidate = action as Record<string, unknown>
  if (destinationProblem(candidate.url) !== null) return null
  if (typeof candidate.label !== 'string' || !candidate.label.trim()) return null
  return {
    id: String(candidate.id ?? ''),
    label: candidate.label.trim().slice(0, 80),
    url: candidate.url as string,
    authRequired: Boolean(candidate.auth_required),
    // Confirmation defaults to required. A missing field must mean "ask", never
    // "go" — the safe reading of an absent value.
    requiresConfirmation: candidate.requires_confirmation !== false,
  }
}

/**
 * Keep only the sources whose page the portal would be willing to link to.
 *
 * A source panel is evidence. Listing a page on a host no approved record can
 * live on would attach the authority of a citation to something that failed
 * every check the citation was supposed to have passed.
 */
export function validateSources(entries: unknown): AnswerSourceLike[] {
  if (!Array.isArray(entries)) return []
  const out: AnswerSourceLike[] = []
  for (const entry of entries) {
    if (!entry || typeof entry !== 'object') continue
    const candidate = entry as Record<string, unknown>
    const url = typeof candidate.url === 'string' ? candidate.url : ''
    if (url && sourceLinkProblem(url) !== null) continue
    const title = typeof candidate.title === 'string' ? candidate.title.trim() : ''
    if (!title && !url) continue
    out.push({
      title: (title || url).slice(0, 160),
      url: url || null,
      host: url ? new URL(url).hostname : null,
      asOf: typeof candidate.as_of === 'string' ? candidate.as_of.slice(0, 10) : null,
      stale: candidate.stale === true,
      language: typeof candidate.language === 'string' ? candidate.language : null,
    })
  }
  return out
}

export type AnswerSourceLike = {
  title: string
  url: string | null
  host: string | null
  asOf: string | null
  stale: boolean
  language: string | null
}

// Backend-hosted images an answer may attach — today, the two team photos on the
// "who made this?" credit.
//
// A third policy, narrower than either of the two above, because an <img> src is
// fetched the moment it renders: no click, no warning. A response body that could
// put an arbitrary host there would have the portal announce each viewer's IP to
// that host — a tracking pixel served through our own UI. So the rule is not "a
// host we like" but "a root-relative path under /static/ on our own origin". An
// absolute URL is refused outright: the server has no reason to send one, so one
// arriving means something is wrong.
//
// The portal is served from the backend's origin, so the path is used as-is; the
// extension resolves the same path against BASE_URL because it runs on
// chrome-extension://. Same rule, two origins.
const IMAGE_PATH = /^\/static\/[A-Za-z0-9._/-]{1,120}\.(?:jpg|jpeg|png|webp|svg)$/i

/** Why `rawPath` may not be rendered as an image, or null if it may be. */
export function imagePathProblem(rawPath: unknown): string | null {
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

export type ValidatedImage = { url: string; caption: string }

/** Keep only the credit photos that are paths on our own backend. */
export function validateImages(entries: unknown): ValidatedImage[] {
  if (!Array.isArray(entries)) return []
  const out: ValidatedImage[] = []
  const seen = new Set<string>()
  for (const entry of entries) {
    if (!entry || typeof entry !== 'object') continue
    const candidate = entry as { url?: unknown; caption?: unknown }
    if (imagePathProblem(candidate.url) !== null) continue
    const url = candidate.url as string
    if (seen.has(url)) continue
    seen.add(url)
    const caption = typeof candidate.caption === 'string' ? candidate.caption.trim() : ''
    out.push({ url, caption: caption.slice(0, 120) })
  }
  return out.slice(0, 4)
}
