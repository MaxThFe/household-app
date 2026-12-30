import { useState, useEffect, useRef } from 'react'
import { api, LightRoom } from '../api/client'

const STEP = 10
const MIN = 10
const MAX = 100
// Taps settle for this long before going to the bulbs, so +++ is one write.
const SEND_AFTER_MS = 600

/** WiZ lights, one row per room with bulbs. Renders nothing without any. */
export function Lights() {
  const [rooms, setRooms] = useState<LightRoom[]>([])

  // The backend serves its own cached poll, so this is cheap to repeat.
  const load = () => api.lights.list().then(setRooms).catch(() => {})

  useEffect(() => {
    load()
    const id = setInterval(load, 15_000)
    return () => clearInterval(id)
  }, [])

  if (rooms.length === 0) return null

  return (
    <section className="panel">
      <div className="panel-h"><h2>Lights</h2></div>
      <div className="list-card">
        {rooms.map(r => <LightRow key={r.room} light={r} onSent={load} />)}
      </div>
    </section>
  )
}

function LightRow({ light: l, onSent }: { light: LightRoom; onSent: () => void }) {
  // What has been dialled in or switched but not confirmed by a reload yet.
  const [draft, setDraft] = useState<{ on?: boolean; brightness?: number } | null>(null)
  const [sending, setSending] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const timer = useRef<ReturnType<typeof setTimeout>>()

  useEffect(() => () => clearTimeout(timer.current), [])

  const isOn = draft?.on ?? (draft?.brightness !== undefined ? true : l.on > 0)
  const brightness = draft?.brightness ?? l.brightness
  const offline = l.reachable === 0

  const send = (change: { on?: boolean; brightness?: number }) => {
    setSending(true)
    api.lights.set(l.room, change)
      .then(() => {
        setError(null)
        onSent()
      })
      .catch(() => setError("Couldn't reach the lights"))
      .finally(() => {
        setSending(false)
        setDraft(null)
      })
  }

  const nudge = (delta: number) => {
    const from = brightness ?? MIN
    // Raising from off starts at the brightness the bulbs come back on at.
    const next = !isOn && delta > 0 ? from : Math.min(MAX, Math.max(MIN, from + delta))
    setDraft({ brightness: next })
    setError(null)
    clearTimeout(timer.current)
    timer.current = setTimeout(() => send({ brightness: next }), SEND_AFTER_MS)
  }

  const toggle = () => {
    clearTimeout(timer.current)
    setDraft({ on: !isOn })
    setError(null)
    send({ on: !isOn })
  }

  const status = offline ? 'Not reachable'
    : !isOn ? 'Off'
    : l.lights > 1 ? `${draft ? l.reachable : l.on} of ${l.lights} on`
    : 'On'
  const missing = !offline && l.reachable < l.lights ? ` · ${l.lights - l.reachable} not reachable` : ''

  return (
    <div className="list-row" style={{ padding: '12px 0' }}>
      <div style={{ flex: 1, minWidth: 0 }}>
        <p style={{ fontSize: 15, fontWeight: 500 }}>{l.room}</p>
        <p className="row-sub" style={{ color: error ? 'var(--accent-red)' : undefined }}>
          {error ?? (sending ? 'Setting…' : status + missing)}
        </p>
      </div>
      <div className="stepper">
        <button aria-label="Dimmer" disabled={offline || !isOn || (brightness ?? MIN) <= MIN} onClick={() => nudge(-STEP)}>−</button>
        <b style={{ color: isOn && !offline ? 'var(--text-primary)' : 'var(--text-muted)' }}>
          {brightness !== null && !offline ? `${brightness}%` : '–'}
        </b>
        <button aria-label="Brighter" disabled={offline || (isOn && (brightness ?? MAX) >= MAX)} onClick={() => nudge(STEP)}>+</button>
      </div>
      <button
        className={`switch${isOn && !offline ? ' on' : ''}`}
        role="switch"
        aria-checked={isOn && !offline}
        aria-label={`${l.room} lights`}
        disabled={offline}
        onClick={toggle}
      >
        <i />
      </button>
    </div>
  )
}
