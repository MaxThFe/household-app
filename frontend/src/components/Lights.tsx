import { useState, useEffect, useRef, ReactNode } from 'react'
import { api, LightRoom } from '../api/client'

const STEP = 10
const MIN = 10
const MAX = 100
// Taps settle for this long before going to the bulbs, so +++ is one write.
const SEND_AFTER_MS = 600

type Change = { on?: boolean; brightness?: number }

/** WiZ lights, one row per room with bulbs. Renders nothing without any. */
export function Lights() {
  const [rooms, setRooms] = useState<LightRoom[]>([])
  const [open, setOpen] = useState<Set<string>>(new Set())

  // The backend serves its own cached poll, so this is cheap to repeat.
  const load = () => api.lights.list().then(setRooms).catch(() => {})

  useEffect(() => {
    load()
    const id = setInterval(load, 15_000)
    return () => clearInterval(id)
  }, [])

  if (rooms.length === 0) return null

  const toggleOpen = (room: string) => setOpen(prev => {
    const next = new Set(prev)
    if (next.has(room)) next.delete(room)
    else next.add(room)
    return next
  })

  return (
    <section className="panel">
      <div className="panel-h"><h2>Lights</h2></div>
      <div className="list-card">
        {rooms.map(r => {
          const expandable = r.bulbs.length > 1
          const isOpen = expandable && open.has(r.room)
          const status = r.reachable === 0 ? 'Not reachable'
            : r.on === 0 ? 'Off'
            : r.lights > 1 ? `${r.on} of ${r.lights} on`
            : 'On'
          const missing = r.reachable > 0 && r.reachable < r.lights ? ` · ${r.lights - r.reachable} not reachable` : ''
          return (
            <div key={r.room}>
              {/* The room row always sets every bulb in it, even after single ones were changed. */}
              <ControlRow
                title={r.room}
                status={status + missing}
                on={r.on > 0}
                brightness={r.brightness}
                offline={r.reachable === 0}
                send={change => api.lights.set(r.room, change)}
                onSent={load}
                leading={expandable
                  ? (
                    <button
                      className={`chevron${isOpen ? ' open' : ''}`}
                      aria-label={isOpen ? `Hide ${r.room} lights` : `Show ${r.room} lights`}
                      aria-expanded={isOpen}
                      onClick={() => toggleOpen(r.room)}
                    >
                      ›
                    </button>
                  )
                  : <span className="chevron-space" />}
              />
              {isOpen && r.bulbs.map(b => (
                <ControlRow
                  key={b.name}
                  title={b.name}
                  status={!b.reachable ? 'Not reachable' : b.on ? 'On' : 'Off'}
                  on={b.on}
                  brightness={b.brightness}
                  offline={!b.reachable}
                  send={change => api.lights.setBulb(r.room, b.name, change)}
                  onSent={load}
                  leading={<span className="chevron-space" />}
                  nested
                />
              ))}
            </div>
          )
        })}
      </div>
    </section>
  )
}

function ControlRow({ title, status, on, brightness: polled, offline, send, onSent, leading, nested }: {
  title: string
  status: string
  on: boolean
  brightness: number | null
  offline: boolean
  send: (change: Change) => Promise<void>
  onSent: () => void
  leading: ReactNode
  nested?: boolean
}) {
  // What has been dialled in or switched but not confirmed by a reload yet.
  const [draft, setDraft] = useState<Change | null>(null)
  const [sending, setSending] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const timer = useRef<ReturnType<typeof setTimeout>>()

  useEffect(() => () => clearTimeout(timer.current), [])

  const isOn = draft?.on ?? (draft?.brightness !== undefined ? true : on)
  const brightness = draft?.brightness ?? polled

  const submit = (change: Change) => {
    setSending(true)
    send(change)
      .then(() => {
        setError(null)
        onSent()
      })
      .catch(() => setError("Couldn't reach the light"))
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
    timer.current = setTimeout(() => submit({ brightness: next }), SEND_AFTER_MS)
  }

  const toggle = () => {
    clearTimeout(timer.current)
    setDraft({ on: !isOn })
    setError(null)
    submit({ on: !isOn })
  }

  const lit = isOn && !offline

  return (
    <div className={`list-row${nested ? ' nested' : ''}`} style={{ padding: '12px 0' }}>
      {leading}
      <div style={{ flex: 1, minWidth: 0 }}>
        <p style={{ fontSize: nested ? 14 : 15, fontWeight: 500 }}>{title}</p>
        <p className="row-sub" style={{ color: error ? 'var(--accent-red)' : undefined }}>
          {error ?? (sending ? 'Setting…' : draft ? (isOn ? 'On' : 'Off') : status)}
        </p>
      </div>
      <div className="stepper">
        <button aria-label="Dimmer" disabled={offline || !isOn || (brightness ?? MIN) <= MIN} onClick={() => nudge(-STEP)}>−</button>
        <b style={{ color: lit ? 'var(--text-primary)' : 'var(--text-muted)' }}>
          {brightness !== null && !offline ? `${brightness}%` : '–'}
        </b>
        <button aria-label="Brighter" disabled={offline || (isOn && (brightness ?? MAX) >= MAX)} onClick={() => nudge(STEP)}>+</button>
      </div>
      <button
        className={`switch${lit ? ' on' : ''}`}
        role="switch"
        aria-checked={lit}
        aria-label={`${title} light`}
        disabled={offline}
        onClick={toggle}
      >
        <i />
      </button>
    </div>
  )
}
