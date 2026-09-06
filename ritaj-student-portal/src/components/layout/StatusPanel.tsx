import { CircleAlert, CircleCheck, CircleDashed, RotateCw, X } from 'lucide-react'
import { modesOf, type Capabilities } from '../../api/capabilities'
import { useI18n } from '../../i18n'

type Props = {
  open: boolean
  onClose: () => void
  capabilities: Capabilities | null
  error: string | null
  onRetry: () => void
}

// Replaces NotificationsPanel, which showed three invented notifications
// ("your registration slot opens tomorrow", "a payment was added to your
// account", "your advisor approved your plan") to a product that has no student
// account to notify anyone about. What a student can usefully be told instead is
// whether the assistant is able to answer at all right now.
export function StatusPanel({ open, onClose, capabilities, error, onRetry }: Props) {
  const { s } = useI18n()

  // Read `modes`, not the legacy top-level `ready`. The old line said "ready to
  // answer" whenever the backend's single flag was true, which stayed true with
  // the day's provider quota spent and with the circuit breaker open — so the
  // panel reported health that the very next question disproved.
  const modes = modesOf(capabilities)
  const state = error
    ? { icon: CircleAlert, tone: 'is-error', text: s.status_unreachable }
    : !modes
      ? { icon: CircleDashed, tone: 'is-pending', text: s.status_loading }
      : modes.ready
        ? { icon: CircleCheck, tone: 'is-ok', text: s.status_ready }
        : { icon: CircleAlert, tone: 'is-pending', text: s.status_not_ready }
  const StateIcon = state.icon

  // Each capability separately, because they fail separately. The page finder
  // needs no corpus, no model and no quota; it is the one that survives.
  const features = modes
    ? [
        { label: s.mode_navigation, on: modes.navigation_ready },
        { label: s.mode_retrieval, on: modes.retrieval_ready },
        { label: s.mode_generation, on: modes.generation_ready },
      ]
    : []

  return (
    <aside className={`notifications-panel ${open ? 'is-open' : ''}`} aria-hidden={!open}>
      <div className="notifications-panel__head">
        <div>
          <span className="eyebrow">{s.status_eyebrow}</span>
          <h2>{s.status_title}</h2>
        </div>
        <button className="icon-button" onClick={onClose} aria-label={s.aria_close_panel}>
          <X size={20} />
        </button>
      </div>

      <div className={`status-line ${state.tone}`}>
        <StateIcon size={20} />
        <strong>{state.text}</strong>
      </div>

      {features.length > 0 && (
        <>
          <p className="panel-subhead">{s.status_modes_title}</p>
          <ul className="status-modes">
            {features.map((feature) => (
              <li key={feature.label} className={feature.on ? 'is-ok' : 'is-off'}>
                {feature.on ? <CircleCheck size={16} /> : <CircleAlert size={16} />}
                <span>{feature.label}</span>
                <em>{feature.on ? s.mode_on : s.mode_off}</em>
              </li>
            ))}
          </ul>
        </>
      )}

      <dl className="status-facts">
        <div>
          <dt>{s.status_corpus_version}</dt>
          <dd>{capabilities?.corpus.version ?? s.status_none}</dd>
        </div>
        <div>
          <dt>{s.status_documents}</dt>
          <dd>{capabilities?.corpus.documents ?? 0}</dd>
        </div>
        <div>
          <dt>{s.status_chunks}</dt>
          <dd>{capabilities?.corpus.chunks ?? 0}</dd>
        </div>
        <div>
          <dt>{s.stat_topics}</dt>
          <dd>{capabilities?.topics.length ?? 0}</dd>
        </div>
        <div>
          <dt>{s.stat_destinations}</dt>
          <dd>{capabilities?.navigation.length ?? 0}</dd>
        </div>
      </dl>

      {capabilities?.corpus?.serving_problem && (
        <p className="panel-note">{capabilities.corpus.serving_problem}</p>
      )}
      {modes && !modes.retrieval_ready && <p className="panel-note">{s.status_retrieval_off}</p>}
      {modes && modes.retrieval_ready && !modes.generation_ready && (
        <p className="panel-note">{s.status_generation_off}</p>
      )}

      <button className="secondary-button full-button" onClick={onRetry}>
        <RotateCw size={16} /> {s.status_retry}
      </button>
    </aside>
  )
}
