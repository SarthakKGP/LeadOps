import { useEffect, useState } from 'react'
import Activity from 'lucide-react/icons/activity'
import BadgeCheck from 'lucide-react/icons/badge-check'
import ChevronDown from 'lucide-react/icons/chevron-down'
import ClipboardPenLine from 'lucide-react/icons/clipboard-pen-line'
import FileText from 'lucide-react/icons/file-text'
import History from 'lucide-react/icons/rotate-ccw-clock'
import RotateCcw from 'lucide-react/icons/rotate-ccw'
import Send from 'lucide-react/icons/send'
import Shield from 'lucide-react/icons/shield'
import X from 'lucide-react/icons/x'
import { api, useResource } from './api'
import { EnrichmentEvidence, Extraction } from './Intake'
import { Badge, canRetry, ErrorNote, Intro, Json, Link, PageTitle, pretty, Spinner, stamp } from './ui'

const editable = ['contact_name', 'email', 'company_name', 'company_domain', 'budget', 'intent', 'urgency', 'summary']
const options = { intent: ['SALES', 'PARTNERSHIP', 'SUPPORT', 'SPAM', 'UNKNOWN'], urgency: ['HIGH', 'MEDIUM', 'LOW'] }
const pending = lead => lead.processing_state !== 'complete' || ['PENDING', 'IN_PROGRESS'].includes(lead.delivery.state)
const stageNames = {
  input_validation: 'Input validation', deduplication: 'Deduplication', gemini_attempt: 'Gemini request',
  schema_and_grounding: 'Schema validation and evidence grounding', email_verification: 'DNS and MX verification',
  website_verification: 'Website verification', routing: 'Routing decision', webhook_attempt: 'Webhook attempt',
  provider_quota: 'Provider quota',
}

function Timeline({ events }) {
  return <>
    {!events.length && <p className="muted">No trace events recorded.</p>}
    <ol className="timeline">{events.map(item => <li key={item.id}>
      <details open={item.stage === 'routing' ? true : undefined}>
        <summary><ChevronDown size={17} /><strong>{stageNames[item.stage] || pretty(item.stage)}</strong>
          <Badge value={item.outcome} kind="event" />
          <span className="muted timing">{stamp(item.started_at)}{item.duration_ms != null && ` · ${item.duration_ms.toLocaleString()} ms`}</span></summary>
        <div className="trace-body">
          {item.details.reason && <p>{item.details.reason}</p>}
          {item.details.error_code && <p className="trace-error">{pretty(item.details.error_code)}</p>}
          {item.details.confidence_source === 'fallback_sentinel' && <p className="fallback">Confidence 0.0 is the fallback sentinel.</p>}
          {item.details.retry_in_seconds != null && <p>Retry in {item.details.retry_in_seconds} seconds</p>}
          {item.details.predicates && <div className="predicates">{Object.entries(item.details.predicates).map(([key, value]) =>
            <div key={key}><span>{key === 'confidence_at_least_0_75' ? 'Confidence at least 0.75' : pretty(key)}</span>
              <Badge kind="event" value={value === null ? 'unknown' : value ? 'yes' : 'no'} /></div>)}</div>}
          <Json value={item.details} />
        </div>
      </details>
    </li>)}</ol>
  </>
}

function ReviewForm({ lead, changed }) {
  const fields = lead.extracted
  const [edits, setEdits] = useState(Object.fromEntries(editable.map(key => [key, fields[key] ?? ''])))
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)

  async function submit(event) {
    event.preventDefault()
    const action = event.nativeEvent.submitter?.value || 'save'
    setBusy(true)
    setError(null)
    const changes = Object.fromEntries(editable.filter(key => edits[key] !== (fields[key] ?? ''))
      .map(key => [key, edits[key] === '' && !['intent', 'urgency', 'summary'].includes(key) ? null : edits[key]]))
    try {
      const result = await api.review(lead.lead_id, { version: lead.version, action, edits: changes, reason: reason.trim() || null })
      changed(action === 'save' ? 'Corrections saved.' : `Lead ${pretty(result.status).toLowerCase()}.`)
    } catch (failure) {
      if (failure.status === 409) changed('This record changed. The latest version is shown. Reapply your corrections.')
      else setError(failure)
    } finally {
      setBusy(false)
    }
  }
  return <form className="stack" onSubmit={submit}>
    <div className="form-grid">
      {editable.map(key => <label key={key} className={key === 'summary' ? 'wide' : undefined}>{pretty(key)}
        {options[key] ? <select value={edits[key]} onChange={e => setEdits({ ...edits, [key]: e.target.value })}>
          {options[key].map(choice => <option key={choice}>{choice}</option>)}
        </select> : key === 'summary' ? <textarea rows={3} required maxLength={500} value={edits[key]} onChange={e => setEdits({ ...edits, [key]: e.target.value })} /> :
          <input maxLength={254} type={key === 'email' ? 'email' : 'text'} value={edits[key]} onChange={e => setEdits({ ...edits, [key]: e.target.value })} />}
      </label>)}
    </div>
    <label>Review reason<textarea rows={2} value={reason} maxLength={500} onChange={e => setReason(e.target.value)}
      placeholder="Required for approval, rejection, and contact or company changes." /></label>
    <ErrorNote error={error} />
    <div className="actions"><button className="button" value="save" type="submit" disabled={busy}>Save corrections</button>
      <button className="button primary" value="approve" type="submit" disabled={busy || !reason.trim()}><BadgeCheck size={17} />Approve lead</button>
      <button className="button danger" value="reject" type="submit" disabled={busy || !reason.trim()}><X size={17} />Reject lead</button>
    </div>
  </form>
}

export function DeliveryPanel({ lead, changed }) {
  const delivery = lead.delivery
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)
  async function retry() {
    setBusy(true)
    setError(null)
    try {
      await api.retry(lead.lead_id)
      changed('Webhook retry queued.')
    } catch (failure) {
      setError(failure)
    } finally {
      setBusy(false)
    }
  }
  return <section className="panel">
    <Intro icon={Send} title="Webhook delivery" />
    <div className="actions"><Badge kind="delivery" value={delivery.state} />
      {canRetry.has(delivery.state) && <button className="button small" disabled={busy} type="button" onClick={retry}><RotateCcw size={15} />Retry delivery</button>}
    </div>
    <ErrorNote error={error} />
    {delivery.attempts.length > 0 && <div className="table-scroll"><table><thead><tr><th>Attempt</th><th>Outcome</th><th>HTTP</th><th>Destination</th><th>Started</th><th>Duration</th></tr></thead><tbody>
      {delivery.attempts.map(attempt => <tr key={attempt.number}>
        <td>{attempt.number}</td><td><Badge kind="delivery" value={attempt.outcome} />{attempt.error_code && <div className="muted">{pretty(attempt.error_code)}</div>}</td>
        <td>{attempt.http_status ?? '—'}</td><td>{attempt.destination_origin}</td><td>{stamp(attempt.started_at)}</td>
        <td>{attempt.duration_ms != null ? `${attempt.duration_ms.toLocaleString()} ms` : '—'}</td>
      </tr>)}
    </tbody></table></div>}
    {delivery.attempts.length === 0 && <p className="muted section-break">No delivery attempts recorded.</p>}
  </section>
}

export default function LeadDetail({ id, go }) {
  const resource = useResource(`/api/leads/${encodeURIComponent(id)}`, pending)
  const [notice, setNotice] = useState('')
  const lead = resource.data
  const changed = message => { setNotice(message); resource.refresh() }
  const visibleId = lead?.lead_id
  const fallback = lead?.trace.some(event => event.stage === 'extraction' && event.details.confidence_source === 'fallback_sentinel')
  useEffect(() => {
    if (visibleId && window.location.hash === '#trace') document.getElementById('trace')?.scrollIntoView()
  }, [visibleId])

  return <>
    <PageTitle title={lead?.extracted?.contact_name || lead?.extracted?.company_name || 'Lead inspection'}
      description={lead ? `${pretty(lead.source)} · Received ${stamp(lead.created_at)}` : 'Inspect extraction, review history, and pipeline decisions.'}>
      <Link href="/" go={go} className="button">Back to leads</Link>
      <a href="#trace" className="button">Execution trace</a>
    </PageTitle>
    {notice && <div role="status" className="notice success">{notice}</div>}
    <ErrorNote error={resource.error} retry={resource.refresh} />
    {resource.loading && <Spinner />}
    {lead && <>
      <div className="decision panel"><Badge value={lead.status} /><p>{lead.routing_reason || 'This inquiry is still processing.'}</p>
        {lead.initial && <span className="muted">Initial decision · {pretty(lead.initial.status)}</span>}
      </div>
      <div className="split">
        <section className="panel"><Intro icon={FileText} title="Original inquiry" /><pre className="raw">{lead.raw_text}</pre>
          <details className="section-break"><summary>Original AI extraction</summary><Json value={lead.initial?.extracted ?? null} /></details></section>
        <section className="panel"><Intro icon={Shield} title="Current extraction" /><Extraction data={lead.extracted} fallback={fallback} />
          <div className="section-break"><h3>Enrichment evidence</h3><EnrichmentEvidence data={lead.enrichment} /></div>
        </section>
      </div>
      {lead.status === 'NEEDS_REVIEW' && <section className="panel" id="review">
        <Intro icon={ClipboardPenLine} title="Human review">The original extraction and score are retained in the audit trail.</Intro>
        <ReviewForm key={lead.version} lead={lead} changed={changed} />
      </section>}
      <section className="panel"><Intro icon={History} title="Review history" />
        {lead.reviews.length ? <ul className="history">{lead.reviews.map(item => <li key={item.id}>
          <strong>{pretty(item.outcome)}</strong> <span className="muted">{stamp(item.finished_at)}</span>
          <p>{item.details.reason || 'Corrections saved.'}</p>
        </li>)}</ul> : <p className="muted">No human review has been recorded.</p>}
      </section>
      <DeliveryPanel lead={lead} changed={changed} />
      <section className="panel" id="trace"><Intro icon={Activity} title="Execution trace">Persisted pipeline events and measured timings.</Intro><Timeline events={lead.trace} /></section>
    </>}
  </>
}
