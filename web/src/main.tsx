import { useCallback, useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { createRoot } from 'react-dom/client'
import {
  ApiError, api, bytes, fileName, folderName, title,
  type Config, type Immich, type Profile, type Queue, type Recording, type Settings, type Worker,
} from './api'
import { ProfileFields, SettingsForm, WorkerPicker, WorkersView } from './settings'
import './style.css'

const tabs = ['Import', 'Review', 'History', 'Workers', 'Settings'] as const
type Tab = typeof tabs[number]
type Catalogue = { items: Recording[]; total: number; folders: string[] }
type Result = { jobs: number[]; rejected: { id: number; reason: string }[] }
type Removal = { token: string; outputs: { path: string }[] }

function Brand() {
  return <div className="brand"><div className="brand-mark" aria-hidden="true"><i /><i /></div>
    <div>Insta360<span>Stitch Server</span></div></div>
}

function SignIn({ done }: { done: () => void }) {
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  async function submit(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      await api('/login', 'POST', { password })
      done()
    } catch (problem) {
      setError((problem as Error).message)
    } finally { setBusy(false) }
  }
  return <main className="signin">
    <Brand />
    <form className="panel" onSubmit={submit}>
      <h1>Sign in</h1>
      <p className="subtle">Use the administrator password from your controller setup.</p>
      <label className="field">Administrator password
        <input type="password" autoComplete="current-password" value={password}
          onChange={event => setPassword(event.target.value)} required autoFocus />
      </label>
      {error && <p className="banner error" role="alert">{error}</p>}
      <button className="primary" disabled={busy}>{busy ? 'Signing in…' : 'Sign in'}</button>
    </form>
  </main>
}

function stateName(row: Recording) {
  if (row.availability === 'missing') return 'Source missing'
  if (row.disposition !== 'pending') return title(row.disposition)
  if (row.classification === 'companion') return 'Companion'
  if (!row.ready) return 'Waiting for source'
  const names: Record<string, string> = {
    flat_candidate: 'Ready to confirm', pending_probe: 'Probe required', review: 'Review',
    sphere_video: 'Ready for stitch', sphere_photo: 'Ready for stitch',
  }
  return names[row.classification] ?? title(row.classification)
}

function plannedRoute(config: Config, worker: Worker | undefined, target: string) {
  if (target === 'local') return 'Direct read · local staging'
  if (target === 'any') return 'Route chosen with the available worker'
  if (!worker?.online) return 'Waiting for remote worker'
  const roots = worker.capabilities.roots ?? []
  const direct = config.transfer !== 'transfer-only' && roots.includes(config.storage_id)
  const resultPolicy = config.result_transfer ?? config.transfer
  const sharedStage = !!config.shared_staging_path && resultPolicy !== 'transfer-only' && roots.includes(config.staging_id)
  if ((config.transfer === 'shared-only' && !direct) || (resultPolicy === 'shared-only' && !sharedStage)) return 'Required shared mappings missing'
  if (!worker.capabilities.transfer && (!direct || !sharedStage)) return 'Worker cannot transfer files'
  return `${direct ? 'Direct read' : 'Stream input'} · ${sharedStage ? 'Shared staging' : 'Stream result'}`
}

function capturePreview(row: Recording, profile: Profile) {
  const capture = row.evidence?.capture
  if (!capture?.utc) {
    if (!capture?.wall) return ''
    const shifted = new Date(capture.wall + 'Z')
    if (!Number.isFinite(shifted.getTime())) return ''
    shifted.setUTCMinutes(shifted.getUTCMinutes() + profile.clock_shift_minutes)
    return `${shifted.toISOString().slice(0, 19).replace('T', ' ')} wall time`
  }
  const instant = new Date(Date.parse(capture.utc) + profile.clock_shift_minutes * 60_000)
  if (!Number.isFinite(instant.getTime())) return ''
  try {
    return instant.toLocaleString(undefined, {
      timeZone: profile.timezone || 'UTC', dateStyle: 'medium', timeStyle: 'long',
    })
  } catch { return 'Enter a valid IANA timezone' }
}

function Modal({ heading, children, close }: { heading: string; children: ReactNode; close: () => void }) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    ref.current?.showModal()
  }, [])
  return <dialog ref={ref} onCancel={event => { event.preventDefault(); close() }}>
    <div className="dialog-head"><h2>{heading}</h2><button aria-label="Close dialog" onClick={close}>×</button></div>
    {children}
  </dialog>
}

function ManualForm({ row, onSubmit, busy }: {
  row: Recording; onSubmit: (mode: string, data: FormData) => void; busy: boolean
}) {
  const [mode, setMode] = useState('upload')
  const [kind, setKind] = useState(row.kind === 'insp' ? 'sphere_photo' : row.kind === 'mp4' ? 'flat' : 'sphere_video')
  const [path, setPath] = useState(row.proposed)
  return <form className="dialog-form" onSubmit={event => {
    event.preventDefault()
    onSubmit(mode, new FormData(event.currentTarget))
  }}>
    <p className="subtle">{row.path}</p>
    <label className="field">Manual action<select value={mode} onChange={event => setMode(event.target.value)}>
      <option value="upload">Upload finished export</option>
      <option value="adopt">Adopt file in viewing library</option>
      <option value="handled">Mark handled without a file</option>
    </select></label>
    {mode !== 'handled' && <>
      <label className="field">Intended media<select name="kind" value={kind} onChange={event => {
        setKind(event.target.value)
        setPath(value => value.replace(/\.[^.]+$/, event.target.value === 'sphere_photo' ? '.jpg' : '.mp4'))
      }}>
        <option value="flat">Flat MP4</option><option value="sphere_video">360 video</option><option value="sphere_photo">360 photo</option>
      </select></label>
      <label className="field">Path relative to viewing library<input name="path" value={path}
        onChange={event => setPath(event.target.value)} required /></label>
      {mode === 'upload' && <label className="field">Export file
        <input type="file" name="file" accept={kind === 'sphere_photo' ? '.jpg,.jpeg' : '.mp4'} required />
      </label>}
    </>}
    <button className="primary" disabled={busy}>{mode === 'upload' ? 'Validate and publish' : mode === 'adopt' ? 'Validate and adopt' : 'Mark handled'}</button>
  </form>
}

function App() {
  const [settings, setSettings] = useState<Settings | null>(null)
  const [auth, setAuth] = useState<'loading' | 'signed-out' | 'signed-in'>('loading')
  const [tab, setTab] = useState<Tab>('Import')
  const [catalogue, setCatalogue] = useState<Catalogue>({ items: [], total: 0, folders: [] })
  const [workers, setWorkers] = useState<Worker[]>([])
  const [queue, setQueue] = useState<Queue>({ items: [], mode: 'running', safe_to_stop: true })
  const [immich, setImmich] = useState<Immich | null>(null)
  const [query, setQuery] = useState('')
  const [filter, setFilter] = useState('all')
  const [folder, setFolder] = useState('')
  const [offset, setOffset] = useState(0)
  const [selected, setSelected] = useState<number[]>([])
  const [jobSelection, setJobSelection] = useState<number[]>([])
  const [target, setTarget] = useState('')
  const [historyTarget, setHistoryTarget] = useState('any')
  const [busy, setBusy] = useState(false)
  const [loading, setLoading] = useState(true)
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')
  const [manual, setManual] = useState<Recording | null>(null)
  const [profile, setProfile] = useState<Profile | null>(null)
  const [confirming, setConfirming] = useState(false)
  const [flatConfirmed, setFlatConfirmed] = useState(false)
  const [removal, setRemoval] = useState<Removal | null>(null)
  const [details, setDetails] = useState<Recording | null>(null)
  const [credentials, setCredentials] = useState<{ id: string; token: string } | null>(null)

  function handleError(problem: unknown) {
    if (problem instanceof ApiError && problem.status === 401) setAuth('signed-out')
    setError((problem as Error).message)
  }

  const loadSettings = useCallback(async () => {
    try {
      const current = await api<Settings>('/settings')
      setSettings(current)
      setAuth('signed-in')
      return current
    } catch (problem) {
      if (!(problem instanceof ApiError && problem.status === 401)) setError((problem as Error).message)
      setAuth('signed-out')
      return null
    }
  }, [])

  const refresh = useCallback(async () => {
    const params = new URLSearchParams({ q: query, review: String(tab === 'Review'), folder, offset: String(offset) })
    try {
      const [sources, jobHistory, workerList, health] = await Promise.all([
        api<Catalogue>(`/sources?${params}`), api<Queue>('/jobs'), api<Worker[]>('/workers'), api<Settings>('/settings'),
      ])
      setCatalogue(sources)
      setQueue(jobHistory)
      setWorkers(workerList)
      setSettings(health)
      if (tab === 'History') setImmich(await api<Immich>('/immich'))
    } catch (problem) { handleError(problem) }
    finally { setLoading(false) }
  }, [query, tab, folder, offset])

  useEffect(() => { void loadSettings() }, [loadSettings])
  useEffect(() => {
    if (auth !== 'signed-in') return
    const first = window.setTimeout(() => { void refresh() }, 100)
    const timer = window.setInterval(() => { if (!document.hidden) void refresh() }, 2500)
    return () => { window.clearTimeout(first); window.clearInterval(timer) }
  }, [auth, refresh])

  async function act(work: () => Promise<void>) {
    setBusy(true)
    setError('')
    setNotice('')
    try { await work(); await refresh() }
    catch (problem) { handleError(problem) }
    finally { setBusy(false) }
  }

  function go(next: Tab) {
    setTab(next)
    setFolder('')
    setQuery('')
    setFilter('all')
    setOffset(0)
    setSelected([])
    setNotice('')
    setError('')
  }

  function select(set: (values: number[]) => void, current: number[], id: number) {
    set(current.includes(id) ? current.filter(value => value !== id) : [...current, id])
  }

  if (auth === 'loading') return <main className="signin"><Brand /><p role="status">Connecting to controller…</p></main>
  if (auth === 'signed-out' || !settings) return <SignIn done={() => void loadSettings()} />

  const config = settings.values
  const active = queue.items.filter(job => ['queued', 'running', 'validating', 'publishing'].includes(job.state))
  const view = !settings.configured ? 'Settings' : tab
  const effectiveTarget = target || config.default_worker
  const rows = catalogue.items.filter(row => filter === 'all' || (
    filter === 'ready' ? row.ready && row.disposition === 'pending' &&
      ['flat_candidate', 'sphere_video', 'sphere_photo'].includes(row.classification)
      : filter === 'review' ? ['review', 'pending_probe'].includes(row.classification) : row.disposition === filter
  ))
  const chosen = catalogue.items.filter(row => selected.includes(row.id))
  const needsFlat = chosen.some(row => row.classification === 'flat_candidate' && row.disposition === 'pending')
  const allVisible = rows.length > 0 && rows.every(row => selected.includes(row.id))
  const showImport = view === 'Import' || view === 'Review'
  const route = plannedRoute(config, workers.find(worker => worker.id === effectiveTarget), effectiveTarget)
  const online = workers.filter(worker => worker.online).length

  function processSelection(probe = false) {
    return act(async () => {
      const result = await api<Result>('/jobs', 'POST', {
        ids: selected, target: effectiveTarget, action: probe ? 'probe' : undefined,
        confirm_flat: flatConfirmed, profile: profile ?? undefined,
      })
      setConfirming(false)
      setSelected(result.rejected.map(item => item.id))
      if (result.jobs.length) setNotice(`${result.jobs.length} ${probe ? 'probe' : 'job'}${result.jobs.length === 1 ? '' : 's'} queued.`)
      if (result.rejected.length) setError(result.rejected.map(item => {
        const name = catalogue.items.find(row => row.id === item.id)?.path
        return name ? `${fileName(name)} · ${item.reason}` : item.reason
      }).join('\n'))
    })
  }

  function changeDisposition(value: string) {
    return act(async () => {
      const result = await api<{ changed: number }>('/disposition', 'POST', { ids: selected, value })
      setNotice(`${result.changed} recording${result.changed === 1 ? '' : 's'} updated.`)
      setSelected([])
    })
  }

  function manualSubmit(mode: string, data: FormData) {
    if (!manual) return
    return act(async () => {
      if (mode === 'handled') {
        const result = await api<{ changed: number }>('/disposition', 'POST', { ids: [manual.id], value: 'handled' })
        if (!result.changed) throw new Error('Cancel active work or resolve the registered output first.')
      } else if (mode === 'adopt') {
        await api('/manual/adopt', 'POST', { source: manual.id, path: data.get('path'), kind: data.get('kind') })
      } else {
        await api(`/manual/upload/${manual.id}`, 'POST', data)
      }
      setNotice(mode === 'upload' ? 'Manual export validated and queued for publication.' : 'Manual disposition saved.')
      setManual(null)
      setDetails(null)
    })
  }

  function controlJobs(action: string, ids = jobSelection) {
    return act(async () => {
      const result = await api<{ changed: number }>('/jobs/control', 'POST', { ids, action, target: historyTarget })
      setNotice(`${result.changed} jobs updated.`)
      setJobSelection([])
    })
  }

  async function remove() {
    if (!removal) return
    await act(async () => {
      const result = await api<{ removed: string[]; conflicts: string[] }>('/removals/confirm', 'POST', { token: removal.token })
      setRemoval(null)
      setSelected([])
      setNotice(`${result.removed.length} managed viewing copies removed.`)
      if (result.conflicts.length) setError(`Files that changed after preview: ${result.conflicts.join(', ')}`)
    })
  }

  return <div className="shell">
    <a className="skip-link" href="#content">Skip to content</a>
    <aside className="sidebar">
      <Brand />
      <nav aria-label="Main navigation">
        {tabs.map((name, index) => <button key={name} onClick={() => go(name)} disabled={!settings.configured && name !== 'Settings'}
          aria-current={view === name ? 'page' : undefined} className={view === name ? 'current' : ''}>
          <span className="nav-icon" aria-hidden="true">{['▤', '◇', '◷', '▣', '⚙'][index]}</span>{name}
          {name === 'History' && active.length > 0 && <span className="nav-count">{active.length}</span>}
        </button>)}
      </nav>
      <div className="sidebar-bottom">
        <span className={`status-dot ${online ? 'active' : ''}`} /> {online} worker{online === 1 ? '' : 's'} online
        <button className="text-button" onClick={() => void act(async () => { await api('/logout', 'POST'); setAuth('signed-out') })}>Sign out</button>
      </div>
    </aside>
    <main id="content">
      <header className="page-header">
        <div><h1>{settings.configured ? view === 'Import' ? 'Import recordings' : view : 'Set up storage'}</h1>
          {showImport && <p>{view === 'Review' ? 'Inspect exceptions or attach a manual export.' : 'Select recordings and send them to a worker.'}</p>}
          {view === 'History' && <p>{queue.safe_to_stop ? 'Safe to stop. No work is in flight.' : 'Processing or publishing work is in flight.'}</p>}
        </div>
        {showImport && <button className="primary" disabled={busy} onClick={() => void act(async () => {
          const result = await api<{ detail: string; seen?: number }>('/scan', 'POST')
          setNotice(result.seen === undefined ? result.detail : `${result.detail} · ${result.seen} files seen.`)
        })}>Scan folders</button>}
      </header>
      {error && <div role="alert" className="banner error"><span>{error}</span><button aria-label="Dismiss error" onClick={() => setError('')}>×</button></div>}
      {notice && <div role="status" className="banner notice"><span>{notice}</span><button aria-label="Dismiss notice" onClick={() => setNotice('')}>×</button></div>}
      {showImport && <>
        {settings.root?.healthy === 0 && <p className="banner warning" role="status">{settings.root.detail}</p>}
        <section className="panel catalog-panel">
          <div className="catalog-tools">
            <label className="search"><span className="sr-only">Search filenames and folders</span>
              <input type="search" placeholder="Search recordings…" value={query} onChange={event => {
                setQuery(event.target.value); setOffset(0); setSelected([])
              }} />
            </label>
            <label><span className="sr-only">Folder</span><select value={folder} onChange={event => {
              setFolder(event.target.value); setOffset(0); setSelected([])
            }}>
              <option value="">All folders</option>
              {catalogue.folders?.map(name => <option value={name} key={name}>{name}</option>)}
            </select></label>
            <label><span className="sr-only">Filter recordings</span><select value={filter} onChange={event => {
              setFilter(event.target.value); setSelected([])
            }}>
              <option value="all">All statuses</option><option value="ready">Ready to process</option>
              <option value="review">Needs review</option><option value="skipped">Skipped</option>
              <option value="published">Published</option><option value="handled">Handled manually</option>
            </select></label>
            <span className="recording-count">{catalogue.total} recording{catalogue.total === 1 ? '' : 's'}</span>
          </div>
          <div className="table-scroll">
            <table>
              <thead><tr>
                <th scope="col" className="select-cell"><input type="checkbox" aria-label="Select all visible recordings" checked={allVisible}
                  onChange={() => setSelected(allVisible ? [] : rows.map(row => row.id))} /></th>
                <th scope="col">Recording</th><th scope="col">Size</th><th scope="col">Status</th>
                <th scope="col">Viewing copy</th><th scope="col"><span className="sr-only">Actions</span></th>
              </tr></thead>
              <tbody>
                {rows.map(row => <tr key={row.id} className={selected.includes(row.id) ? 'selected-row' : ''}>
                  <td className="select-cell"><input type="checkbox" aria-label={`Select ${row.path}`}
                    checked={selected.includes(row.id)} onChange={() => select(setSelected, selected, row.id)} /></td>
                  <td><button className="file-button" onClick={() => setDetails(row)}>{fileName(row.path)}</button>
                    <span className="cell-sub">{folderName(row.path) || 'Root'}{row.evidence?.model && ` · ${row.evidence.model}`}</span></td>
                  <td className="mono">{bytes(row.identity.size)}</td>
                  <td><span className={`pill ${row.disposition === 'published' || (row.ready && row.classification.startsWith('sphere')) ? 'green'
                    : row.classification === 'review' || row.classification === 'pending_probe' ? 'amber' : 'neutral'}`}>{stateName(row)}</span>
                    <span className="cell-sub">{row.disposition === 'pending' ? row.reason : ''}</span></td>
                  <td>{row.classification === 'companion' ? '—' :
                    <><span className="output-name">{fileName(row.published_path ?? row.proposed)}</span>
                      {row.evidence?.width && <span className="cell-sub">{row.evidence.width} × {row.evidence.height}</span>}</>}</td>
                  <td>{row.classification !== 'companion' && row.disposition !== 'published' &&
                    <button className="quiet" onClick={() => setManual(row)} aria-label={`Manual options for ${row.path}`}>Manual</button>}</td>
                </tr>)}
              </tbody>
            </table>
          </div>
          {rows.length === 0 && <div className="empty-text"><strong>{loading ? 'Loading recordings…' : 'No recordings here'}</strong>
            <p>{loading ? '' : query || filter !== 'all' || folder ? 'Try another search or filter.' :
              view === 'Review' ? 'No catalog exceptions match this view.' : 'Scan the recordings folder to populate your library.'}</p></div>}
          {catalogue.total > 500 && <div className="pages">
            <button disabled={offset === 0} onClick={() => { setOffset(offset - 500); setSelected([]) }}>Previous</button>
            <span>{offset + 1}–{Math.min(offset + 500, catalogue.total)} of {catalogue.total}</span>
            <button disabled={offset + 500 >= catalogue.total} onClick={() => { setOffset(offset + 500); setSelected([]) }}>Next</button>
          </div>}
        </section>
        <section className="batch-bar" aria-label="Selected recordings">
          <div className="selection-summary"><strong>{selected.length} selected</strong><span>{route}</span></div>
          <div className="button-row">
            <WorkerPicker workers={workers} local={config.local_worker} value={effectiveTarget} onChange={setTarget} />
            <button disabled={!selected.length || busy} onClick={() => void changeDisposition('skipped')}>Skip</button>
            {chosen.some(row => ['skipped', 'handled'].includes(row.disposition)) &&
              <button disabled={busy} onClick={() => void changeDisposition('pending')}>Restore</button>}
            {chosen.some(row => row.classification === 'pending_probe') &&
              <button disabled={busy} onClick={() => void processSelection(true)}>Probe</button>}
            {chosen.some(row => row.availability === 'missing' && row.ownership === 'managed') &&
              <button disabled={busy} onClick={() => void act(async () => {
                setRemoval(await api<Removal>('/removals/preview', 'POST', { ids: selected }))
              })}>Preview removal</button>}
            <button className="primary" disabled={!selected.length || busy} onClick={() => {
              setFlatConfirmed(false); setProfile(null); setConfirming(true)
            }}>Process</button>
          </div>
        </section>
      </>}
      {view === 'History' && <>
        <div className="panel history-controls">
          <div className="button-row">
            {[['running', 'Resume queue'], ['paused', 'Pause queue'], ['draining', 'Finish current work']].map(([mode, label]) =>
              <button key={mode} disabled={busy || queue.mode === mode} onClick={() => void act(async () => {
                await api(`/queue/${mode}`, 'POST')
              })}>{label}</button>)}
          </div>
          <button disabled={busy || queue.shutdown_requested} onClick={() => {
            if (window.confirm('Stop this controller after all active work finishes?')) void act(async () => {
              await api('/shutdown', 'POST')
              setNotice('The controller will stop after active work finishes.')
            })
          }}>Finish and stop server</button>
          <span className={`pill ${queue.safe_to_stop ? 'green' : 'amber'}`}>{queue.safe_to_stop ? 'Safe to stop' : title(queue.mode)}</span>
        </div>
        <section className="panel">
          <div className="catalog-tools">
            <WorkerPicker workers={workers} local={config.local_worker} value={historyTarget} onChange={setHistoryTarget} label="Retarget to" />
            <button disabled={!jobSelection.length || busy} onClick={() => void controlJobs('retarget')}>Retarget queued</button>
            <button disabled={!jobSelection.length || busy} onClick={() => void controlJobs('cancel')}>Cancel selected</button>
          </div>
          <div className="table-scroll"><table>
            <thead><tr><th className="select-cell" scope="col">Select</th><th scope="col">Recording</th>
              <th scope="col">State</th><th scope="col">Worker</th><th scope="col">Attempts</th><th scope="col">Actions</th></tr></thead>
            <tbody>{queue.items.map(job => <tr key={job.id}>
              <td className="select-cell"><input type="checkbox" aria-label={`Select job ${job.id}`}
                checked={jobSelection.includes(job.id)} onChange={() => select(setJobSelection, jobSelection, job.id)} /></td>
              <td><strong>{fileName(job.path)}</strong><span className="cell-sub">{title(job.action)} · #{job.id}</span></td>
              <td><span className={`pill ${job.state === 'done' ? 'green' : job.state === 'review' ? 'amber' : 'neutral'}`}>{title(job.state)}</span>
                {job.state === 'running' && <progress aria-label={`Progress for job ${job.id}`} max={1} value={job.progress ?? 0} />}
                {(job.waiting || job.message) && <span className="cell-sub">{job.waiting ?? job.message}</span>}
                {job.eta_seconds !== undefined && <span className="cell-sub">About {Math.max(1, Math.ceil(job.eta_seconds / 60))} min left</span>}
                {job.render?.estimated_bps ? <span className="cell-sub">
                  {(job.render.estimated_bps / 1e6).toFixed(1)} Mbps planned{job.render.estimated_bytes && ` · ${bytes(job.render.estimated_bytes)}`}
                </span> : null}
                {job.media?.actual_bps ? <span className="cell-sub">
                  {(job.media.actual_bps / 1e6).toFixed(1)} Mbps measured{job.media.bytes && ` · ${bytes(job.media.bytes)}`}
                </span> : null}</td>
              <td>{job.worker_name ?? (job.target === 'any' ? 'Any eligible' : workers.find(worker => worker.id === job.target)?.name ?? 'Local')}</td>
              <td className="mono">{job.attempts}</td>
              <td>{['review', 'canceled', 'interrupted'].includes(job.state) &&
                <button onClick={() => void controlJobs('retry', [job.id])} disabled={busy}>Retry</button>}
                {['running', 'validating'].includes(job.state) &&
                  <button disabled={busy} onClick={() => {
                    if (window.confirm('Cancel the current attempt and restart on the selected target?')) void controlJobs('restart', [job.id])
                  }}>Restart</button>}</td>
            </tr>)}</tbody>
          </table></div>
          {queue.items.length === 0 && <p className="empty-text">No imports have been queued.</p>}
        </section>
        {immich?.enabled && <section className="panel form-panel">
          <h2>Immich library scans</h2>
          {immich.items.length ? <ul>{immich.items.map(item => <li key={item.batch}>
            Batch {item.batch.slice(0, 8)} · {title(item.state)} · {item.attempts} attempts
          </li>)}</ul> : <p>No library scans requested yet.</p>}
          <button disabled={busy || !immich.items.some(item => item.state === 'retry')}
            onClick={() => void act(async () => { await api('/immich/retry', 'POST') })}>Retry failed scans</button>
        </section>}
      </>}
      {view === 'Workers' && <WorkersView workers={workers} credentials={credentials}
        enroll={name => void act(async () => { setCredentials(await api('/workers', 'POST', { name })) })}
        control={(id, action) => void act(async () => { await api(`/workers/${id}`, 'POST', { action }) })} />}
      {view === 'Settings' && <SettingsForm settings={settings} workers={workers} busy={busy}
        save={values => void act(async () => {
          setSettings(await api('/settings', 'PUT', values))
          setTarget('')
          go(settings.configured ? 'Settings' : 'Import')
          setNotice('Settings saved.')
        })} />}
    </main>
    {details && <Modal heading={fileName(details.path)} close={() => setDetails(null)}>
      <div className="dialog-form">
        <p className="subtle">{details.path}</p>
        <dl><dt>Status</dt><dd>{stateName(details)} · {details.reason}</dd>
          <dt>Output path</dt><dd>{details.published_path ?? details.proposed}</dd>
          {details.evidence?.fps && <><dt>Source cadence</dt><dd>{details.evidence.fps} fps</dd></>}
          {details.evidence?.sdk && <><dt>SDK evidence</dt><dd>{details.evidence.sdk} · Mode {details.evidence.mode}</dd></>}
          {details.evidence?.capture && <><dt>Capture time</dt><dd>{details.evidence.capture.wall ??
            details.evidence.capture.utc ?? 'Unknown'} {details.evidence.capture.offset ?? ''}</dd></>}
          {details.evidence?.gps_status && <><dt>GPS evidence</dt><dd>{title(details.evidence.gps_status)}</dd></>}
          {details.companions.length > 0 && <><dt>Companions</dt><dd>{details.companions.join(', ')}</dd></>}
        </dl>
        {details.disposition !== 'published' && details.classification !== 'companion' &&
          <button onClick={() => { setManual(details); setDetails(null) }}>Manual options</button>}
      </div>
    </Modal>}
    {manual && <Modal heading="Manual export" close={() => setManual(null)}>
      {error && <p className="banner error" role="alert">{error}</p>}
      <ManualForm row={manual} onSubmit={(mode, data) => void manualSubmit(mode, data)} busy={busy} />
    </Modal>}
    {confirming && <Modal heading="Review import plan" close={() => setConfirming(false)}>
      <form className="dialog-form" onSubmit={event => { event.preventDefault(); void processSelection() }}>
        <p>{selected.length} selected · {workers.find(worker => worker.id === effectiveTarget)?.name ??
          (effectiveTarget === 'local' ? 'Local' : 'Any eligible worker')}</p>
        <p className="subtle">{route}</p>
        {needsFlat && <label className="check"><input type="checkbox" checked={flatConfirmed}
          onChange={event => setFlatConfirmed(event.target.checked)} /> Confirm selected flat MP4s are already viewable and may be copied as-is.</label>}
        {chosen.some(row => row.classification.startsWith('sphere')) && <>
          <label className="check"><input type="checkbox" checked={!!profile}
            onChange={event => setProfile(event.target.checked ? config.profile : null)} /> Override the render profile for this selection</label>
          {profile && <ProfileFields profile={profile} change={setProfile} />}
          {chosen.filter(row => row.evidence?.capture).slice(0, 3).map(row =>
            <p className="subtle" key={row.id}>{fileName(row.path)} · {capturePreview(row, profile ?? config.profile)}</p>)}
        </>}
        <button className="primary" disabled={busy || (needsFlat && !flatConfirmed)}>Queue {selected.length === 1 ? 'recording' : 'recordings'}</button>
      </form>
    </Modal>}
    {removal && <Modal heading="Remove managed viewing copies" close={() => setRemoval(null)}>
      <div className="dialog-form">
        <p>The corresponding originals are missing after a healthy scan. Confirm removal of these viewing copies.</p>
        <ul>{removal.outputs.map(item => <li key={item.path}>{item.path}</li>)}</ul>
        <button className="danger" disabled={busy} onClick={() => void remove()}>Remove viewing copies</button>
      </div>
    </Modal>}
  </div>
}

createRoot(document.getElementById('root')!).render(<App />)
