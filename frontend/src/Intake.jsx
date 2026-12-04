import { useRef, useState } from 'react'
import ArrowUpFromLine from 'lucide-react/icons/arrow-up-from-line'
import ClipboardPenLine from 'lucide-react/icons/clipboard-pen-line'
import Download from 'lucide-react/icons/download'
import FileSpreadsheet from 'lucide-react/icons/file-spreadsheet'
import FileText from 'lucide-react/icons/file-text'
import FlaskConical from 'lucide-react/icons/flask-conical'
import RotateCcw from 'lucide-react/icons/rotate-ccw'
import { api, useResource } from './api'
import { Badge, Confidence, ErrorNote, Intro, Link, PageTitle, pretty, sources, Spinner } from './ui'

const presets = [
  { title: 'Business sales', source: 'email', text: "Hi, I’m Taylor Demo. Could you quote a workflow integration for our team? Our budget is $7,500. Please reply to leadops-demo@python.org. We use python.org." },
  { title: 'Incomplete Gmail inquiry', source: 'form', text: 'Could you share pricing for your integration service? Reply to leadops.synthetic.demo@gmail.com.' },
  { title: 'Obvious spam', source: 'dm', text: 'BUY THOUSANDS OF FAKE FOLLOWERS! LIMITED TIME OFFER!' },
]
const pendingLead = lead => lead.processing_state !== 'complete'
const pendingBatch = data => data.state !== 'complete'
const rowStates = ['queued', 'running', 'processed', 'duplicate', 'failed']

export function Extraction({ data, fallback }) {
  if (!data) return <p className="muted">Extraction is pending.</p>
  const fields = ['contact_name', 'email', 'company_name', 'company_domain', 'intent', 'urgency', 'budget']
  return <>
    <dl className="facts">
      {fields.map(name => <div key={name}><dt>{pretty(name)}</dt><dd>{data[name] ?? '—'}</dd></div>)}
      <div><dt>Confidence</dt><dd><Confidence score={data.confidence_score}
        fallback={fallback ?? (data.summary === 'No validated extraction is available.')} /></dd></div>
    </dl>
    <p className="summary">{data.summary}</p>
    <p className="muted">Missing fields · {data.missing_fields?.map(pretty).join(', ') || 'None'}</p>
  </>
}

export function EnrichmentEvidence({ data }) {
  if (!data) return <p className="muted">Verification is pending.</p>
  return <dl className="facts">
    <div><dt>Email domain</dt><dd>{data.domain_valid ? 'MX verified' : 'Unverified'}</dd></div>
    <div><dt>Free email</dt><dd>{data.is_free_email ? 'Detected' : 'Not detected'}</dd></div>
    <div><dt>Website</dt><dd>{data.website_live ? 'Reachable' : 'Unverified'}{data.website_status_code && ` · HTTP ${data.website_status_code}`}</dd></div>
    <div><dt>Page title</dt><dd>{data.website_title || '—'}</dd></div>
    {Boolean(data.enrichment_errors?.length) && <div className="wide"><dt>Errors</dt><dd>{data.enrichment_errors.map(pretty).join(', ')}</dd></div>}
  </dl>
}

export function SingleIntake({ go }) {
  const [source, setSource] = useState('email')
  const [raw, setRaw] = useState('')
  const [external, setExternal] = useState('')
  const [submitted, setSubmitted] = useState({})
  const [busy, setBusy] = useState(false)
  const asyncResult = useResource(submitted.pending ? `/api/leads/${submitted.pending}` : null, pendingLead)
  const result = submitted.result ?? (asyncResult.data?.status ? asyncResult.data.initial : null)

  async function submit(event) {
    event.preventDefault()
    setBusy(true)
    setSubmitted({})
    try {
      setSubmitted({ result: await api.ingest({ source, raw_text: raw, ...(external ? { external_id: external } : {}) }) })
    } catch (error) {
      setSubmitted(error.details?.lead_id ? { pending: error.details.lead_id } : { error })
    } finally {
      setBusy(false)
    }
  }

  return <>
    <PageTitle title="Single intake" description="Submit an inquiry for extraction, verification, and routing." />
    <div className="split">
      <section className="panel">
        <Intro icon={ClipboardPenLine} title="New inquiry" />
        <form className="stack" onSubmit={submit}>
          <div className="form-grid">
            <label>Source<select value={source} onChange={e => setSource(e.target.value)}>{sources.map(item => <option key={item} value={item}>{pretty(item)}</option>)}</select></label>
            <label>External ID <span className="optional">Optional</span><input value={external} maxLength={128} onChange={e => setExternal(e.target.value)} /></label>
          </div>
          <label>Raw inquiry<textarea rows={9} value={raw} onChange={e => setRaw(e.target.value)} required maxLength={4000} placeholder="Paste a synthetic inquiry…" /></label>
          <div className="form-footer"><div className="actions">
            <button className="button primary" disabled={busy || !raw.trim()} type="submit"><ArrowUpFromLine size={17} />{busy ? 'Processing…' : 'Submit lead'}</button>
            <button className="button" type="button" disabled={busy} onClick={() => { setRaw(''); setExternal(''); setSource('email'); setSubmitted({}) }}><RotateCcw size={16} />Clear</button>
          </div><span className="muted">{raw.length.toLocaleString()} / 4,000</span></div>
        </form>
        <div className="presets"><p><FlaskConical size={16} /> Synthetic example presets</p><div className="actions">
          {presets.map(preset => <button type="button" key={preset.title} className="button small" onClick={() => { setSource(preset.source); setRaw(preset.text); setExternal('') }}>{preset.title}</button>)}
        </div></div>
      </section>
      <section className="panel">
        <Intro icon={FileText} title="Processing result" />
        <ErrorNote error={submitted.error || asyncResult.error} retry={asyncResult.error ? asyncResult.refresh : null} />
        {(busy || (submitted.pending && !result && !asyncResult.error)) && <Spinner>Processing the inquiry…</Spinner>}
        {!busy && !submitted.pending && !result && !submitted.error && <div className="empty"><FileText size={27} /><h3>Awaiting an inquiry</h3><p>Submit a lead to see its extraction and routing decision.</p></div>}
        {result && <div className="stack">
          <div className="decision"><Badge value={result.status} /><p>{result.routing_reason}</p></div>
          <Extraction data={result.extracted} />
          <div className="section-break"><h3>Verification</h3><EnrichmentEvidence data={result.enrichment} /></div>
          <Link className="button" href={`/leads/${result.lead_id}#trace`} go={go}>Inspect execution trace</Link>
        </div>}
        {submitted.pending && !result && <Link className="button" href={`/leads/${submitted.pending}`} go={go}>Open pending lead</Link>}
      </section>
    </div>
  </>
}

export function BatchIntake({ id, go }) {
  const [file, setFile] = useState(null)
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)
  const input = useRef(null)
  const selected = id || localStorage.getItem('leadops-last-batch')
  const batch = useResource(selected ? `/api/batches/${encodeURIComponent(selected)}` : null, pendingBatch)

  async function submit(event) {
    event.preventDefault()
    if (!file) return
    setBusy(true)
    setError(null)
    try {
      const result = await api.upload(file)
      localStorage.setItem('leadops-last-batch', result.batch_id)
      go(`/batch?id=${result.batch_id}`)
      setFile(null)
      if (input.current) input.current.value = ''
    } catch (failure) {
      setError(failure)
    } finally {
      setBusy(false)
    }
  }

  return <>
    <PageTitle title="CSV batches" description="Upload multiple synthetic inquiries and follow each row’s progress." />
    <section className="panel">
      <Intro icon={FileSpreadsheet} title="Upload a CSV">Required columns: source, raw_text. Optional: external_id. Up to 50 rows.</Intro>
      <form className="stack" onSubmit={submit}>
        <label className="drop-zone" onDragOver={e => e.preventDefault()} onDrop={e => { e.preventDefault(); setFile(e.dataTransfer.files[0] || null) }}>
          <FileSpreadsheet size={28} /><strong>{file?.name || 'Choose or drop a CSV file'}</strong>
          <input ref={input} type="file" accept=".csv,text/csv" onChange={e => setFile(e.target.files[0] || null)} />
        </label>
        <ErrorNote error={error} />
        <div className="actions">
          <button className="button primary" disabled={!file || busy} type="submit"><ArrowUpFromLine size={17} />{busy ? 'Uploading…' : 'Upload CSV'}</button>
          <a className="button" href="/sample-leads.csv" download><Download size={16} />Download sample CSV</a>
        </div>
      </form>
    </section>
    <section className="panel">
      <Intro icon={FileText} title="Batch progress">{selected && <>Batch <code>{selected}</code></>}</Intro>
      <ErrorNote error={batch.error} retry={batch.refresh} />
      {batch.loading && <Spinner />}
      {!selected && <div className="empty"><FileSpreadsheet size={26} /><h3>No batch selected</h3><p>Upload a CSV to see row outcomes here.</p></div>}
      {batch.data && <>
        <div className="batch-summary"><Badge kind="delivery" value={batch.data.state} />
          <span>{batch.data.total_rows} rows</span></div>
        <div className="batch-counts">{rowStates.map(state => <div key={state}><span>{pretty(state)}</span><strong>{batch.data.counts[state]}</strong></div>)}</div>
        <div className="table-scroll"><table><thead><tr><th>Row</th><th>State</th><th>Outcome</th><th>Lead</th></tr></thead><tbody>
          {batch.data.rows.map(row => <tr key={row.row}><td>{row.row}</td><td><Badge kind="delivery" value={row.state} /></td>
            <td>{row.error_code ? pretty(row.error_code) : row.lead_state && row.state === 'duplicate' ? `Canonical lead ${row.lead_state}` : '—'}</td>
            <td>{row.lead_id ? <Link href={`/leads/${row.lead_id}`} go={go}>Open lead</Link> : '—'}</td></tr>)}
        </tbody></table></div>
      </>}
    </section>
  </>
}
