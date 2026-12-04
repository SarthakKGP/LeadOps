import { useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import Activity from 'lucide-react/icons/activity'
import BadgeCheck from 'lucide-react/icons/badge-check'
import CircleHelp from 'lucide-react/icons/circle-question-mark'
import ClipboardPenLine from 'lucide-react/icons/clipboard-pen-line'
import Database from 'lucide-react/icons/database'
import Download from 'lucide-react/icons/download'
import FileSpreadsheet from 'lucide-react/icons/file-spreadsheet'
import Inbox from 'lucide-react/icons/inbox'
import Layers3 from 'lucide-react/icons/layers'
import Plus from 'lucide-react/icons/plus'
import RefreshCw from 'lucide-react/icons/refresh-cw'
import Send from 'lucide-react/icons/send'
import Settings2 from 'lucide-react/icons/settings-2'
import ShieldAlert from 'lucide-react/icons/shield-exclamation-point'
import XCircle from 'lucide-react/icons/circle-x'
import { api, useResource } from './api'
import { BatchIntake, SingleIntake } from './Intake'
import LeadDetail from './Detail'
import {
  Badge, canRetry, Confidence, ErrorNote, Intro, Link, PageTitle, pretty, Spinner, stamp, statusList,
} from './ui'
import './styles.css'

const pageSize = 20
const nav = [
  ['/', 'Lead dashboard', Layers3], ['/intake', 'Single intake', ClipboardPenLine],
  ['/batch', 'CSV batches', FileSpreadsheet], ['/settings', 'Webhook settings', Settings2],
]
const statIcons = [Activity, CircleHelp, BadgeCheck, XCircle]
const waitForDeliveries = data => data.items.some(lead => ['PENDING', 'IN_PROGRESS'].includes(lead.webhook_status))

function useLocation() {
  const [url, setUrl] = useState(() => new URL(window.location.href))
  useEffect(() => {
    const locationChanged = () => setUrl(new URL(window.location.href))
    window.addEventListener('popstate', locationChanged)
    return () => window.removeEventListener('popstate', locationChanged)
  }, [])
  const go = href => {
    window.history.pushState(null, '', href)
    setUrl(new URL(window.location.href))
    window.scrollTo(0, 0)
  }
  return { url, go }
}

function filterUrl(status, page = 1) {
  const query = new URLSearchParams()
  if (status) query.set('status', status)
  if (page > 1) query.set('page', page.toString())
  return query.size ? `/?${query}` : '/'
}

function Dashboard({ url, go }) {
  const selected = url.searchParams.get('status')
  const status = statusList.includes(selected) ? selected : ''
  const page = Math.min(50000, Math.max(1, Math.trunc(Number(url.searchParams.get('page'))) || 1))
  const statusQuery = status ? `&status=${status}` : ''
  const leads = useResource(`/api/leads?limit=${pageSize}&offset=${(page - 1) * pageSize}${statusQuery}`, waitForDeliveries)
  const stats = useResource('/api/leads/stats')
  const items = leads.data?.items || []
  const pages = Math.max(1, Math.ceil((leads.data?.total || 0) / pageSize))

  return <>
    <PageTitle title="Lead dashboard" description="Track, verify, and route incoming sales inquiries.">
      <Link className="button" href="/batch" go={go}><FileSpreadsheet size={17} />Import CSV</Link>
      <Link className="button primary" href="/intake" go={go}><Plus size={19} />New lead</Link>
    </PageTitle>
    <section aria-label="Lead totals" className="stats">{statusList.map((key, index) => {
      const Icon = statIcons[index]
      return <Link className={`stat ${key.toLowerCase()}`} key={key} href={filterUrl(key)} go={go}>
        <div><span>{pretty(key)}</span><strong>{stats.data ? stats.data.counts[key].toLocaleString() : '—'}</strong></div>
        <div className="icon-tile"><Icon size={20} /></div>
      </Link>
    })}</section>
    <ErrorNote error={stats.error} retry={stats.refresh} />
    <section className="panel queue">
      <div className="queue-header">
        <Intro icon={Inbox} title="Lead queue">{leads.data ? `${leads.data.total.toLocaleString()} matching ${leads.data.total === 1 ? 'lead' : 'leads'}` : 'Persisted inquiries'}</Intro>
        <div className="actions"><button className="button small" type="button" onClick={() => { leads.refresh(); stats.refresh() }}><RefreshCw size={15} />Refresh</button>
          <a className="button small" href={`/api/leads/export.csv${status ? `?status=${status}` : ''}`} download><Download size={16} />Export CSV</a>
        </div>
      </div>
      <nav className="tabs" aria-label="Filter leads">{['', ...statusList].map(key =>
        <Link key={key || 'all'} go={go} href={filterUrl(key)} aria-current={status === key ? 'page' : undefined}>{key ? pretty(key) : 'All leads'}</Link>)}</nav>
      <ErrorNote error={leads.error} retry={leads.refresh} />
      {leads.loading && <Spinner>Loading leads…</Spinner>}
      {leads.data && (items.length ? <div className="table-scroll"><table>
        <thead><tr><th>Contact / company</th><th>Source</th><th>Intent</th><th>Confidence</th><th>Lead status</th><th>Webhook</th><th>Received</th></tr></thead>
        <tbody>{items.map(lead => <tr key={lead.lead_id}>
          <td><Link href={`/leads/${lead.lead_id}`} go={go} className="lead-link">{lead.contact_name || lead.company_name || 'Unidentified lead'}</Link>
            {lead.company_name && lead.contact_name && <div className="muted">{lead.company_name}</div>}</td>
          <td>{pretty(lead.source)}</td><td>{pretty(lead.intent) || '—'}</td>
          <td><Confidence score={lead.confidence_score} fallback={lead.fallback_confidence} /></td>
          <td><Badge value={lead.status} /></td><td><Badge value={lead.webhook_status} kind="delivery" /></td>
          <td className="date-cell">{stamp(lead.created_at)}</td>
        </tr>)}</tbody>
      </table></div> : <div className="empty">
        <Inbox size={30} /><h3>{status ? 'No leads match this filter' : 'No leads yet'}</h3>
        <p>{status ? 'Choose another status to see more inquiries.' : 'Submit a synthetic inquiry or import a CSV to fill the queue.'}</p>
        <Link className="button" href={status ? '/' : '/intake'} go={go}>{status ? 'Clear filter' : 'Open intake'}</Link>
      </div>)}
      {leads.data && pages > 1 && <footer className="table-footer"><span>Page {page} of {pages}</span><div className="actions">
        {page > 1 && <Link className="button small" href={filterUrl(status, page - 1)} go={go}>Previous</Link>}
        {page < pages && <Link className="button small" href={filterUrl(status, page + 1)} go={go}>Next</Link>}
      </div></footer>}
    </section>
  </>
}

function Settings({ go }) {
  const config = useResource('/api/settings/webhook')
  const latest = useResource('/api/leads?limit=25', waitForDeliveries)
  const [url, setUrl] = useState('')
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState('')
  const [error, setError] = useState(null)
  const deliveries = latest.data?.items.filter(item => item.webhook_status !== 'NOT_APPLICABLE') || []
  async function configure(value) {
    setBusy(true)
    setNotice('')
    setError(null)
    try {
      await api.configure(value)
      setUrl('')
      setNotice(value === null ? 'Webhook destination disabled.' : 'Webhook destination saved.')
      config.refresh()
      latest.refresh()
    } catch (failure) {
      setError(failure)
    } finally {
      setBusy(false)
    }
  }
  async function retry(id) {
    setBusy(true)
    setNotice('')
    setError(null)
    try {
      await api.retry(id)
      setNotice('Webhook retry queued.')
      latest.refresh()
    } catch (failure) {
      setError(failure)
    } finally {
      setBusy(false)
    }
  }
  return <>
    <PageTitle title="Webhook settings" description="Manage the destination for qualified lead deliveries." />
    <div className="notice caution"><ShieldAlert size={21} /><div><strong>Public demonstration workspace</strong><p>Anyone with access can change delivery settings. Use synthetic data and a public test receiver only.</p></div></div>
    {notice && <div className="notice success" role="status">{notice}</div>}
    <ErrorNote error={error} />
    <section className="panel">
      <Intro icon={Send} title="Delivery destination">Only the destination origin is displayed after saving.</Intro>
      <ErrorNote error={config.error} retry={config.refresh} />
      {config.loading && <Spinner />}
      {config.data && <p className="destination"><Badge kind="delivery" value={config.data.enabled ? 'enabled' : 'NOT_CONFIGURED'} />
        {config.data.destination_origin && <code>{config.data.destination_origin}</code>}</p>}
      <form className="stack" onSubmit={e => { e.preventDefault(); configure(url.trim()) }}>
        <label>Destination URL<input type="url" value={url} onChange={e => setUrl(e.target.value)}
          placeholder="https://receiver.example/webhook" required maxLength={2048} autoComplete="off" /></label>
        <p className="muted">Changing or disabling the destination pauses pending sends. A manual retry uses the currently enabled destination. An attempt already in flight may finish.</p>
        <div className="actions"><button type="submit" className="button primary" disabled={!url.trim() || busy}>Save destination</button>
          {config.data?.enabled && <button type="button" className="button danger" disabled={busy} onClick={() => configure(null)}>Disable destination</button>}</div>
      </form>
    </section>
    <section className="panel"><Intro icon={Activity} title="Recent delivery outcomes" />
      <ErrorNote error={latest.error} retry={latest.refresh} />
      {latest.loading && <Spinner />}
      {!latest.loading && !deliveries.length && <p className="muted">No recent lead deliveries.</p>}
      {Boolean(deliveries.length) && <div className="table-scroll"><table><thead><tr><th>Lead</th><th>Lead status</th><th>Delivery</th><th>Action</th></tr></thead>
        <tbody>{deliveries.map(item => <tr key={item.lead_id}><td><Link href={`/leads/${item.lead_id}`} go={go}>{item.contact_name || item.company_name || 'Inspect lead'}</Link></td>
          <td><Badge value={item.status} /></td><td><Badge kind="delivery" value={item.webhook_status} /></td>
          <td>{canRetry.has(item.webhook_status) ? <button className="button small" disabled={busy} type="button" onClick={() => retry(item.lead_id)}>Retry delivery</button>
            : <Link href={`/leads/${item.lead_id}`} go={go}>View attempts</Link>}</td>
        </tr>)}</tbody></table></div>}
    </section>
  </>
}

function App() {
  const { url, go } = useLocation()
  const health = useResource('/api/health')
  const leadId = url.pathname.startsWith('/leads/') ? url.pathname.split('/')[2] : ''
  const activePath = leadId ? '/' : url.pathname
  return <div className="shell min-h-screen">
    <a className="skip-link" href="#main-content">Skip to content</a>
    <aside className="sidebar">
      <Link className="brand" href="/" go={go}><span className="brand-mark"><Layers3 size={23} /></span><span>LeadOps<small>Sales operations</small></span></Link>
      <nav aria-label="Workspace">{nav.map(([path, label, Icon]) =>
        <Link key={path} href={path} go={go} aria-current={activePath === path ? 'page' : undefined}><Icon size={19} />{label}</Link>)}</nav>
      <div className="sidebar-foot"><ShieldAlert size={17} /><span>Synthetic data only</span></div>
    </aside>
    <div className="workspace">
      <header className="topbar"><span>Workspace</span><div className={`health ${health.data ? 'ready' : ''}`}><Database size={16} />
        {health.data ? 'Database ready' : health.error ? 'Database unavailable' : 'Checking database'}</div></header>
      <main id="main-content" className="content">
        {leadId ? <LeadDetail key={leadId} id={leadId} go={go} /> :
          activePath === '/intake' ? <SingleIntake go={go} /> :
            activePath === '/batch' ? <BatchIntake id={url.searchParams.get('id')} go={go} /> :
              activePath === '/settings' ? <Settings go={go} /> : <Dashboard url={url} go={go} />}
      </main>
    </div>
  </div>
}

createRoot(document.getElementById('root')).render(<App />)
