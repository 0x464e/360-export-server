import { useState } from 'react'
import { bytes, title, type Config, type Profile, type Settings, type Worker } from './api'

export function WorkerPicker({ workers, local, value, onChange, label = 'Worker' }: {
  workers: Worker[]; local: boolean; value: string; onChange: (value: string) => void; label?: string
}) {
  const remotes = workers.filter(worker => worker.id !== 'local' && !worker.revoked)
  return <label className="field compact">
    <span>{label}</span>
    <select value={value} onChange={event => onChange(event.target.value)}>
      <option value="any">Any eligible worker</option>
      {(local || value === 'local') && <option value="local">Local{local ? '' : ' · disabled'}</option>}
      {remotes.map(worker => <option key={worker.id} value={worker.id}>
        {worker.name}{worker.online ? worker.paused || worker.draining ? ' · paused' : '' : ' · offline'}
      </option>)}
    </select>
  </label>
}

export function ProfileFields({ profile, change, disabled = false }: {
  profile: Profile; change: (value: Profile) => void; disabled?: boolean
}) {
  const update = <K extends keyof Profile>(key: K, value: Profile[K]) => change({ ...profile, [key]: value })
  return <fieldset className="profile-grid" disabled={disabled}>
    <label className="field">Stitching
      <select value={profile.stitch} onChange={event => update('stitch', event.target.value as Profile['stitch'])}>
        <option value="ai">AI stitching</option><option value="optical">Optical flow</option>
      </select>
    </label>
    <label className="field">Accessory
      <select value={profile.accessory} onChange={event => update('accessory', Number(event.target.value))}>
        <option value={0}>Bare camera</option><option value={-1}>SDK auto-detect</option>
        <option value={11}>Plastic lens guards</option><option value={12}>Glass lens guards</option>
        <option value={9}>Invisible dive case (air)</option><option value={10}>Invisible dive case (water)</option>
        <option value={14}>X5 ND16</option><option value={15}>X5 ND32</option><option value={16}>X5 ND64</option>
      </select>
    </label>
    <label className="field">Resolution cap (width)
      <input type="number" min={1920} max={16384} placeholder="Native" value={profile.width_cap ?? ''}
        onChange={event => update('width_cap', event.target.value ? Number(event.target.value) : null)} />
    </label>
    <label className="field">Video bitrate
      <select value={profile.bitrate_mode} onChange={event => update('bitrate_mode', event.target.value as Profile['bitrate_mode'])}>
        <option value="sdk">SDK default · first video track</option>
        <option value="target">Explicit target</option><option value="combined">Fraction of combined video rates</option>
      </select>
    </label>
    {profile.bitrate_mode === 'target' && <label className="field">Target Mbps
      <input type="number" min={1} max={1000} value={profile.target_mbps}
        onChange={event => update('target_mbps', Number(event.target.value))} />
    </label>}
    {profile.bitrate_mode === 'combined' && <label className="field">Video rate fraction
      <input type="number" min={0.01} max={2} step={0.01} value={profile.fraction}
        onChange={event => update('fraction', Number(event.target.value))} />
    </label>}
    <label className="field">Maximum Mbps
      <input type="number" min={1} max={1000} placeholder="Uncapped" value={profile.max_mbps ?? ''}
        onChange={event => update('max_mbps', event.target.value ? Number(event.target.value) : null)} />
    </label>
    <label className="field">Capture time display zone
      <input placeholder="IANA zone, e.g. Europe/Berlin" value={profile.timezone ?? ''}
        onChange={event => update('timezone', event.target.value || null)} />
    </label>
    <label className="field">Camera clock correction (minutes)
      <input type="number" min={-1440} max={1440} value={profile.clock_shift_minutes}
        onChange={event => update('clock_shift_minutes', Number(event.target.value))} />
    </label>
    <div className="checks">
      <label><input type="checkbox" checked={profile.flowstate}
        onChange={event => update('flowstate', event.target.checked)} /> FlowState</label>
      <label><input type="checkbox" checked={profile.fusion}
        onChange={event => update('fusion', event.target.checked)} /> Lens color and brightness fusion</label>
      <label><input type="checkbox" checked={profile.full_decode}
        onChange={event => update('full_decode', event.target.checked)} /> Validate with full decode</label>
    </div>
  </fieldset>
}

export function SettingsForm({ settings, workers, save, busy }: {
  settings: Settings; workers: Worker[]; save: (values: Config) => void; busy: boolean
}) {
  const [values, setValues] = useState(settings.values)
  const set = <K extends keyof Config>(key: K, value: Config[K]) => setValues(config => ({ ...config, [key]: value }))
  const locked = (key: keyof Config) => settings.locked.includes(key)
  const external = (key: keyof Config) => locked(key) && <span className="field-note">Managed by deployment</span>
  return <form className="settings-form" onSubmit={event => { event.preventDefault(); save(values) }}>
    <section className="panel form-panel">
      <h2>Storage</h2>
      <div className="storage-fields">
        {(['input', 'output', 'staging', 'shared_staging'] as const).map(role => {
          const key = `${role}_path` as const
          const names = { input: 'Recordings folder', output: 'Viewing library', staging: 'Private staging', shared_staging: 'Shared worker staging (optional)' }
          return <label key={role} className="field">
            <span className="field-line">{names[role]} <span className={`pill ${settings.paths[role] === 'available' ? 'green' : 'amber'}`}>{settings.paths[role]}</span></span>
            <input value={values[key]} required={role !== 'shared_staging'} readOnly={locked(key)} placeholder={`/media/${role}`}
              onChange={event => set(key, event.target.value)} />
            {external(key)}
          </label>
        })}
      </div>
      <p className="subtle">Use separate directories. Private staging and the viewing library need the same filesystem. Workers can only map the optional shared staging folder.</p>
      <div className="profile-grid">
        {(['storage_id', 'staging_id', 'input_marker'] as const).map(key => <label className="field" key={key}>
          {key === 'storage_id' ? 'Recordings storage ID' : key === 'staging_id' ? 'Staging storage ID' : 'Optional .stitch-root marker'}
          <input value={values[key]} readOnly={locked(key)} onChange={event => set(key, event.target.value)} />{external(key)}
        </label>)}
      </div>
    </section>
    <section className="panel form-panel">
      <h2>Queue and discovery</h2>
      <div className="profile-grid">
        <fieldset disabled={locked('default_worker')}><WorkerPicker workers={workers} local={values.local_worker}
          value={values.default_worker} onChange={value => set('default_worker', value)} label="Default worker" />{external('default_worker')}</fieldset>
        <label className="field">Input routing
          <select value={values.transfer} disabled={locked('transfer')}
            onChange={event => set('transfer', event.target.value as Config['transfer'])}>
            <option value="auto">Auto · prefer available shares</option><option value="shared-only">Shared only</option>
            <option value="transfer-only">Transfer only</option>
          </select>{external('transfer')}
        </label>
        <label className="field">Result routing
          <select value={values.result_transfer ?? ''} disabled={locked('result_transfer')}
            onChange={event => set('result_transfer', event.target.value as Config['result_transfer'] || null)}>
            <option value="">Use input routing policy</option><option value="auto">Auto · prefer available staging</option>
            <option value="shared-only">Shared staging only</option><option value="transfer-only">Stream result only</option>
          </select>{external('result_transfer')}
        </label>
        <label className="field">Import policy
          <select value={values.policy} disabled={locked('policy')}
            onChange={event => set('policy', event.target.value as Config['policy'])}>
            <option value="manual">Manual approval</option><option value="immediate">Process new verified media</option>
            <option value="delayed">Process new verified media after a delay</option><option value="scheduled">Daily schedule</option>
          </select>{external('policy')}
        </label>
        {([['stable_seconds', 'Stability window (seconds)', 0], ['scan_seconds', 'Scan interval (seconds)', 5],
           ...(values.policy === 'delayed' ? [['delay_seconds', 'Additional delay (seconds)', 0] as const] : [])] as const)
          .map(([key, label, min]) => <label key={key} className="field">{label}
            <input type="number" min={min} readOnly={locked(key)} value={values[key]}
              onChange={event => set(key, Number(event.target.value))} />{external(key)}
          </label>)}
        {values.policy === 'scheduled' && <>
          <label className="field">Daily run time<input type="time" required value={values.schedule_at}
            readOnly={locked('schedule_at')} onChange={event => set('schedule_at', event.target.value)} />{external('schedule_at')}</label>
          <label className="field">Schedule timezone<input required value={values.schedule_zone}
            readOnly={locked('schedule_zone')} onChange={event => set('schedule_zone', event.target.value)} />{external('schedule_zone')}</label>
        </>}
        <label className="field">File limit (GiB)
          <input type="number" min={1} max={8192} readOnly={locked('max_bytes')} value={values.max_bytes / 1024 ** 3}
            onChange={event => set('max_bytes', Number(event.target.value) * 1024 ** 3)} />{external('max_bytes')}
        </label>
        <label className="check"><input type="checkbox" checked={values.local_worker} disabled={locked('local_worker')}
          onChange={event => set('local_worker', event.target.checked)} /> Enable local worker {external('local_worker')}</label>
      </div>
    </section>
    <section className="panel form-panel">
      <h2>Default render profile</h2>
      <ProfileFields profile={values.profile} change={profile => set('profile', profile)} disabled={locked('profile')} />
      {external('profile')}
    </section>
    <button className="primary" disabled={busy}>{settings.configured ? 'Save settings' : 'Save setup'}</button>
  </form>
}

export function WorkersView({ workers, control, enroll, credentials }: {
  workers: Worker[]; control: (id: string, action: string) => void; enroll: (name: string) => void
  credentials: { id: string; token: string } | null
}) {
  const [name, setName] = useState('')
  return <>
    <section className="panel worker-panel">
      {workers.length === 0 && <p className="empty-text">No workers have connected.</p>}
      {workers.map(worker => <article className="worker-row" key={worker.id}>
        <div className="worker-mark" aria-hidden="true">▣</div>
        <div className="worker-meta">
          <h2>{worker.name} <span className={`pill ${worker.online ? 'green' : 'neutral'}`}>
            {worker.revoked ? 'Revoked' : worker.paused ? 'Paused' : worker.draining ? 'Draining' : worker.online ? 'Online' : 'Offline'}
          </span></h2>
          <p>{worker.capabilities.actions?.map(title).join(' · ') || 'Waiting for first connection'}</p>
          <p>{worker.current_job ? `Job #${worker.current_job}` : 'Idle'}
            {worker.capabilities.sdk && ` · SDK ${worker.capabilities.sdk}`}
            {worker.capabilities.scratch_free !== undefined && ` · ${bytes(worker.capabilities.scratch_free)} scratch free`}
            {worker.last_seen && ` · Seen ${new Date(worker.last_seen * 1000).toLocaleTimeString()}`}</p>
          {worker.capabilities.roots?.length ? <p>Shared {worker.capabilities.roots.join(', ')}</p> : null}
        </div>
        {!worker.revoked && <div className="button-row">
          {worker.paused || worker.draining ? <button onClick={() => control(worker.id, 'resume')}>Resume</button>
            : <><button onClick={() => control(worker.id, 'pause')}>Pause</button>
              <button onClick={() => control(worker.id, 'drain')}>Drain</button></>}
          {worker.id !== 'local' && <button className="quiet" onClick={() => {
            if (window.confirm(`Revoke the credential for ${worker.name}?`)) control(worker.id, 'revoke')
          }}>Revoke</button>}
        </div>}
      </article>)}
    </section>
    <section className="panel form-panel">
      <h2>Add a worker</h2>
      <form className="button-row" onSubmit={event => { event.preventDefault(); enroll(name); setName('') }}>
        <label className="field">Worker name<input value={name} onChange={event => setName(event.target.value)}
          required minLength={1} maxLength={48} pattern="[A-Za-z0-9][A-Za-z0-9 ._\-]*" placeholder="Desktop" /></label>
        <button className="primary">Create credential</button>
      </form>
      {credentials && <div className="credential" role="status">
        <p>Save this credential for the worker launcher. The token is shown once.</p>
        <label className="field">Worker ID<input readOnly value={credentials.id} /></label>
        <label className="field">Worker token<input readOnly value={credentials.token} /></label>
      </div>}
    </section>
  </>
}
