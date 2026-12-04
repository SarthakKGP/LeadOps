import AlertCircle from 'lucide-react/icons/circle-exclamation-point'
import LoaderCircle from 'lucide-react/icons/loader-circle'

export const labels = {
  AUTO_QUALIFIED: 'Auto-qualified', NEEDS_REVIEW: 'Needs review', APPROVED: 'Approved', REJECTED: 'Rejected',
  NOT_APPLICABLE: 'Not applicable', NOT_CONFIGURED: 'Not configured', PENDING: 'Pending', IN_PROGRESS: 'In progress',
  DELIVERED: 'Delivered', FAILED: 'Failed', UNKNOWN: 'Unknown', DESTINATION_CHANGED: 'Destination changed',
  dm: 'Direct message', email: 'Email', form: 'Web form', transcript: 'Transcript',
}
export const sources = ['email', 'form', 'dm', 'transcript']
export const statusList = ['AUTO_QUALIFIED', 'NEEDS_REVIEW', 'APPROVED', 'REJECTED']
export const canRetry = new Set(['FAILED', 'UNKNOWN', 'NOT_CONFIGURED', 'DESTINATION_CHANGED'])
export const pretty = value => labels[value] || String(value ?? '').replaceAll('_', ' ').replace(/^./, c => c.toUpperCase())
export const stamp = value => value ? new Date(value).toLocaleString() : '—'

export function Badge({ value, kind = 'lead' }) {
  return <span className={`badge ${kind} ${String(value ?? 'pending').toLowerCase()}`}><i />{pretty(value || 'Processing')}</span>
}

export function Spinner({ children = 'Loading…' }) {
  return <div className="quiet-state" role="status"><LoaderCircle size={18} className="spin" />{children}</div>
}

export function ErrorNote({ error, retry }) {
  if (!error) return null
  return <div className="notice error" role="alert"><AlertCircle size={18} /><span>{error.message}</span>
    {retry && <button type="button" className="button small" onClick={retry}>Try again</button>}</div>
}

export function Link({ href, go, className, children, ...props }) {
  return <a href={href} className={className} {...props} onClick={event => {
    if (event.defaultPrevented || event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return
    event.preventDefault()
    go(href)
  }}>{children}</a>
}

export function PageTitle({ title, description, children }) {
  return <header className="page-title"><div><h1>{title}</h1><p>{description}</p></div>
    {children && <div className="actions">{children}</div>}</header>
}

export function Intro({ icon: Icon, title, children }) {
  return <div className="panel-heading"><div className="icon-tile"><Icon size={19} /></div>
    <div><h2>{title}</h2>{children && <p>{children}</p>}</div></div>
}

export function Json({ value }) {
  return <pre className="json">{JSON.stringify(value, null, 2)}</pre>
}

export function Confidence({ score, fallback }) {
  if (fallback) return <span className="fallback" title="Placeholder used when model extraction is unavailable">Fallback · 0.0</span>
  return score == null ? '—' : `${Math.round(score * 100)}%`
}
