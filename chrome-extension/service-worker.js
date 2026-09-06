// Background service worker: open the side panel, and open validated destinations.
//
// Two jobs, both deliberately small. An MV3 service worker is terminated and
// restarted freely, so it holds no state — everything durable lives in
// chrome.storage.local, owned by the panel.

import { destinationProblem } from './navigation.js'

const PANEL_PATH = 'sidepanel.html'

// Clicking the toolbar icon opens the side panel instead of a popup. This is
// the whole reason for the conversion: a popup closes the moment the student
// clicks back into the Ritaj page, which is exactly when they are following the
// instructions it just gave them. A side panel stays open while they navigate.
//
// PER TAB, not per window (changed 2026-08-25).
//
// `side_panel.default_path` in the manifest makes the panel GLOBAL: Chrome
// enables it for every tab, so opening it once made it appear beside every tab
// in the window — including tabs that have nothing to do with Ritaj. A student
// reading their email got a study assistant docked next to it until they
// closed it by hand.
//
// The fix is two halves, and both are required:
//
//   1. turn the global default OFF (`setOptions` with no tabId), so no tab
//      shows the panel unless it has been asked for;
//   2. turn `openPanelOnActionClick` OFF as well. When it is on, Chrome opens
//      the panel itself using the GLOBAL options and `action.onClicked` never
//      fires — so there is no moment at which this extension could scope the
//      panel to one tab. Handling the click ourselves is what buys that moment.
//
// Chrome then keeps per-tab options keyed by tab id, and drops them when the
// tab closes. Switching tabs hides the panel; switching back shows it again,
// with the conversation intact (it lives in chrome.storage.local, not in the
// panel's DOM).
function applyPanelScope() {
  // Not awaited together: these are independent, and a failure in one should
  // not silently skip the other.
  chrome.sidePanel
    .setPanelBehavior({ openPanelOnActionClick: false })
    .catch((err) => console.error('[ritaj] setPanelBehavior failed', err))
  chrome.sidePanel
    .setOptions({ enabled: false })
    .catch((err) => console.error('[ritaj] disabling the global panel failed', err))
}

chrome.runtime.onInstalled.addListener(applyPanelScope)

// Neither setting survives every browser update path, so both are re-asserted
// on startup. Setting them twice is harmless.
chrome.runtime.onStartup?.addListener(applyPanelScope)

/**
 * Toolbar click: enable the panel for THIS tab, then open it.
 *
 * `tab.id` is all this needs, and `action.onClicked` hands it over without the
 * "tabs" permission — reading `tab.url` or `tab.title` would require it, and
 * this extension deliberately has neither.
 *
 * Deliberately NOT awaited before `open()`. `sidePanel.open()` must be called
 * while the click's user gesture is still live, and awaiting a promise first
 * can spend it — the panel then fails to open with "must be called in response
 * to a user gesture", intermittently and mostly on slower machines. Both calls
 * are issued in the same turn and Chrome applies them in order.
 */
chrome.action.onClicked.addListener((tab) => {
  const tabId = tab?.id
  if (typeof tabId !== 'number') {
    console.warn('[ritaj] toolbar click with no tab id; not opening the panel')
    return
  }
  chrome.sidePanel
    .setOptions({ tabId, path: PANEL_PATH, enabled: true })
    .catch((err) => console.error('[ritaj] enabling the panel for this tab failed', err))
  chrome.sidePanel
    .open({ tabId })
    .catch((err) => console.error('[ritaj] opening the panel failed', err))
})

/**
 * Navigation requests from the panel.
 *
 * The URL is validated HERE as well as in the panel, because this is the
 * context that actually holds the tabs capability. The panel is a web page: a
 * bug or an injected script in it must not be able to turn a message into a
 * navigation to an arbitrary host.
 */
chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  if (message?.type !== 'ritaj:navigate') return false

  const problem = destinationProblem(message.url)
  if (problem !== null) {
    console.warn('[ritaj] navigation refused:', problem)
    sendResponse({ ok: false, reason: 'invalid-destination' })
    return false
  }

  // Always a NEW tab. There used to be a chrome.tabs.query({url: ...}) here
  // that reused an already-open Ritaj tab, which reads as a courtesy and is
  // actually a permission bug: Chrome gates the `url` filter on tabs.query
  // behind the "tabs" permission (or host access to the matched pages), and
  // this extension deliberately requests neither. Without them the filter does
  // not match — it silently returns [] rather than throwing — so the reuse path
  // was dead code that made every open look like a fallback.
  //
  // Adding "tabs" to get it back would be the wrong trade: it grants the
  // ability to read the URL and title of every tab the student has open, to buy
  // a marginal UX nicety on a page they are about to look at anyway. The store
  // listing promises the extension cannot see their browsing; that promise is
  // worth more than the reuse.
  chrome.tabs.create({ url: message.url, active: true }, (tab) => {
    // Promise rejection is not the failure mode here — the callback form
    // reports through lastError, and reading it is also what stops Chrome
    // logging "Unchecked runtime.lastError" into the student's console.
    const err = chrome.runtime.lastError
    if (err || !tab) {
      console.warn('[ritaj] tabs.create failed:', err?.message ?? 'no tab returned')
      sendResponse({ ok: false, reason: 'open-failed' })
      return
    }
    sendResponse({ ok: true })
  })

  return true // keep the message channel open for the async sendResponse
})
