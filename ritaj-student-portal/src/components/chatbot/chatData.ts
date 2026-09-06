import type { AnswerSource, NavigationAction, PageLink, TeamImage } from '../../api/chat'

export type ChatMessage = {
  id: number
  role: 'user' | 'assistant'
  content: string
  time: string
  links?: PageLink[]
  images?: TeamImage[]
  // A reviewed navigation destination offered with this answer. Validated
  // client-side before it is rendered — never taken on the response's word.
  navigation?: NavigationAction
  // The pages this answer rested on: title, host and capture date.
  sources?: AnswerSource[]
  // True when this bubble holds an error rather than an answer. Rendered
  // differently, and — the point — it can carry nothing else.
  failed?: boolean
}

// Message ids must be unique and strictly increasing. They used to be
// `Date.now()` for the user turn and `Date.now() + 1` for the assistant's, so
// two messages sent inside the same millisecond produced a COLLISION: the
// second user turn took the id the previous assistant bubble already had.
// React then keyed two different messages the same, and a patch aimed at one
// bubble could land on the other — which is how a fresh quota error ended up
// rendered beside the previous answer's content (QA case r1-12). A counter
// cannot collide with itself.
let _messageId = 0
export const nextMessageId = (): number => (_messageId += 1)

// One conversation in *this* browser session. Nothing is persisted: the server
// is stateless by design and the client owns the transcript, so a reload starts
// clean. That is also why the sidebar can list these honestly — they are real
// conversations the student had a moment ago, unlike the four hard-coded
// "recent chats" ("COMP 433 exam date", "Financial record details") this file
// used to export, which appeared identically for every visitor on first load.
export type Conversation = {
  id: string
  title: string
  messages: ChatMessage[]
}

// `initialMessages`, `suggestions`, `recentChats` and `answerFor` are gone.
// `answerFor` was a keyword-matching fake responder that invented balances,
// exam dates and remaining credit hours in the UI layer — a second, ungrounded
// answer path sitting next to the cited one.

export const newSessionId = (): string =>
  typeof crypto !== 'undefined' && crypto.randomUUID
    ? crypto.randomUUID()
    : `${Date.now()}-${Math.random().toString(36).slice(2)}`

// A conversation is titled by its first question, which is the only label the
// client can produce without asking the student for one.
export function titleFor(conversation: Conversation, fallback: string): string {
  const first = conversation.messages.find((message) => message.role === 'user')
  if (!first) return fallback
  return first.content.length > 42 ? `${first.content.slice(0, 42)}…` : first.content
}
