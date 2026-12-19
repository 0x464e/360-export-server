export type Profile = {
  stitch: 'ai' | 'optical'
  flowstate: boolean
  fusion: boolean
  accessory: number
  width_cap: number | null
  bitrate_mode: 'sdk' | 'target' | 'combined'
  target_mbps: number
  fraction: number
  max_mbps: number | null
  full_decode: boolean
  timezone: string | null
  clock_shift_minutes: number
}

export type Config = {
  input_path: string
  output_path: string
  staging_path: string
  shared_staging_path: string
  input_marker: string
  storage_id: string
  staging_id: string
  local_worker: boolean
  default_worker: string
  stable_seconds: number
  scan_seconds: number
  delay_seconds: number
  max_bytes: number
  transfer: 'auto' | 'shared-only' | 'transfer-only'
  result_transfer: 'auto' | 'shared-only' | 'transfer-only' | null
  policy: 'manual' | 'immediate' | 'delayed' | 'scheduled'
  schedule_at: string
  schedule_zone: string
  profile: Profile
}

export type Settings = {
  values: Config
  locked: (keyof Config)[]
  configured: boolean
  paths: Record<'input' | 'output' | 'staging' | 'shared_staging', string>
  root: { healthy: number; detail: string } | null
  queue_mode: string
}

export type Recording = {
  id: number
  path: string
  kind: string
  identity: { size: number }
  availability: string
  classification: string
  reason: string
  companions: string[]
  disposition: string
  evidence: {
    model?: string; width?: number; height?: number; fps?: string; mode?: number
    sdk?: string; gps_status?: string; seconds?: number
    capture?: { utc: string | null; wall: string | null; offset: string | null; provenance: string }
    track_bps?: number[]
  } | null
  ready: boolean
  proposed: string
  ownership: string | null
  published_path: string | null
}

export type Worker = {
  id: string
  name: string
  online: boolean
  paused: boolean
  draining: boolean
  revoked: boolean
  last_seen: number | null
  current_job: number | null
  capabilities: {
    actions?: string[]; roots?: string[]; sdk?: string | null; scratch_free?: number
    transfer?: boolean; protocol?: number
  }
}

export type Job = {
  id: number; source: number; path: string; action: string; target: string; state: string
  message: string | null; worker_name: string | null; waiting?: string; progress: number | null
  attempts: number; started: number | null; ended: number | null
  eta_seconds?: number
  render?: { estimated_bps: number; estimated_bytes: number | null } | null
  media?: { actual_bps?: number; bytes?: number } | null
}

export type Queue = { items: Job[]; mode: string; safe_to_stop: boolean; shutdown_requested?: boolean }
export type Immich = { enabled: boolean; items: { batch: string; state: string; attempts: number }[] }

export class ApiError extends Error {
  status: number

  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

export async function api<T>(path: string, method = 'GET', body?: unknown): Promise<T> {
  const multipart = body instanceof FormData
  const headers: Record<string, string> = { 'X-Export360-Request': '1' }
  if (body !== undefined && !multipart) headers['Content-Type'] = 'application/json'
  const response = await fetch('/api' + path, {
    method,
    headers,
    body: multipart ? body : body === undefined ? undefined : JSON.stringify(body),
  })
  if (!response.ok) {
    const payload = await response.json().catch(() => ({}))
    throw new ApiError(response.status, typeof payload.detail === 'string'
      ? payload.detail : 'The controller could not complete this request.')
  }
  return response.json()
}

export const fileName = (path: string) => path.split('/').at(-1) ?? path
export const folderName = (path: string) => path.split('/').slice(0, -1).join('/')
export const title = (text: string) => text.replaceAll('_', ' ').replace(/^./, c => c.toUpperCase())
export function bytes(value: number) {
  return value >= 1024 ** 3 ? `${(value / 1024 ** 3).toFixed(1)} GiB`
    : value >= 1024 ** 2 ? `${(value / 1024 ** 2).toFixed(1)} MiB`
    : `${(value / 1024).toFixed(0)} KiB`
}
