import { Fragment, useState, useEffect, useMemo } from 'react'
import { useSearchParams } from 'react-router-dom'
import { api, SensorHistory, SensorSeriesInfo } from '../api/client'
import LineChart, { ChartSeries } from '../components/LineChart'
import { Lights } from '../components/Lights'
import { Thermostats } from '../components/Thermostats'
import { PageHeader } from '../components/ui'

// Colour identifies the room; the metrics live in separate charts, so a
// single fixed order is all that is needed.
const ROOM_COLORS = ['#C2502E', '#5B4FD6', '#2E7D5B']

/** Local datetime in the format <input type="datetime-local"> expects. */
function toLocalInput(d: Date): string {
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`
}

// Quick ranges, each ending now. Picking one writes concrete from/to values,
// so the URL keeps describing exactly what the charts show.
const PRESETS = [
  { key: 'today', label: 'Today', from: () => { const d = new Date(); d.setHours(0, 0, 0, 0); return d } },
  { key: '24h', label: '24 hours', from: () => new Date(Date.now() - 24 * 3600_000) },
  { key: '7d', label: '7 days', from: () => new Date(Date.now() - 7 * 24 * 3600_000) },
] as const

export default function Rooms() {
  // The whole view lives in the query string: range and hidden series. Each
  // change pushes a history entry, so back returns to the previous chart and
  // the URL can be shared or bookmarked as-is.
  const [params, setParams] = useSearchParams()

  const defaults = useMemo(() => ({
    from: toLocalInput(new Date(Date.now() - 24 * 3600_000)),
    to: toLocalInput(new Date()),
  }), [])

  const start = params.get('from') ?? defaults.from
  const end = params.get('to') ?? defaults.to
  const off = useMemo(
    () => new Set((params.get('hide') ?? '').split(',').filter(Boolean)),
    [params],
  )

  const [available, setAvailable] = useState<SensorSeriesInfo[]>([])

  // Open on a range that actually holds data: the last 24 h, or the whole
  // history when there is less than that. Written once the extent is known, so
  // a fresh install does not stare at an empty 24 h window. Replace rather than
  // push, or back would land on the bare /rooms again.
  useEffect(() => {
    if (params.get('from') && params.get('to')) return
    if (!available.length) return
    const starts = available.map(s => s.first_ts).filter((t): t is number => t !== null)
    const next = new URLSearchParams(params)
    next.set('from', starts.length
      ? toLocalInput(new Date(Math.max(Date.now() - 24 * 3600_000, Math.min(...starts) * 1000)))
      : defaults.from)
    next.set('to', defaults.to)
    next.set('range', '24h')
    setParams(next, { replace: true })
  }, [available])

  // A from/to with no preset named came from the pickers (or an older link).
  const range = params.get('range') ?? (params.get('from') ? 'custom' : '24h')

  const pickRange = (key: string) => {
    const next = new URLSearchParams(params)
    next.set('range', key)
    const preset = PRESETS.find(p => p.key === key)
    if (preset) {
      next.set('from', toLocalInput(preset.from()))
      next.set('to', toLocalInput(new Date()))
    }
    setParams(next)
  }

  const setBound = (key: 'from' | 'to', value: string) => {
    if (!value) return
    const next = new URLSearchParams(params)
    next.set(key, value)
    next.set('range', 'custom')
    setParams(next)
  }

  const update = (key: string, value: string) => {
    const next = new URLSearchParams(params)
    if (value) next.set(key, value)
    else next.delete(key)
    setParams(next)
  }

  const [history, setHistory] = useState<SensorHistory[]>([])

  // Rooms, metrics and units all come from /sensors/series, so nothing about
  // the sensor set is restated here — a new metric shows up on its own.
  const rooms = useMemo(
    () => [...new Set(available.map(s => s.room))],
    [available],
  )

  // Each metric charts only the rooms that report it: every sensor room has
  // temperature and humidity, but only rooms with a valve have a position.
  const metrics = useMemo(() => {
    const byMetric = new Map<string, { unit: string, rooms: string[] }>()
    available.forEach(s => {
      const m = byMetric.get(s.metric) ?? { unit: s.unit, rooms: [] }
      m.rooms.push(s.room)
      byMetric.set(s.metric, m)
    })
    return [...byMetric].map(([key, { unit, rooms }]) => {
      const words = key.replace(/_/g, ' ')
      return { key, unit, rooms, label: words.charAt(0).toUpperCase() + words.slice(1) }
    })
  }, [available])

  useEffect(() => {
    api.sensors.series().then(setAvailable).catch(() => {})
  }, [])

  const wanted = available
    .map(s => `${s.room}:${s.metric}`)
    .filter(key => !off.has(key))
  const wantedKey = wanted.join(',')

  useEffect(() => {
    if (!wanted.length) return setHistory([])
    const from = new Date(start)
    const to = new Date(end)
    if (!(from < to)) return
    api.sensors.history(from, to, wanted).then(setHistory).catch(() => {})
    // wantedKey stands in for the wanted array, which is rebuilt every render.
  }, [wantedKey, start, end])

  const toggle = (key: string) => {
    const next = new Set(off)
    next.has(key) ? next.delete(key) : next.add(key)
    update('hide', [...next].join(','))
  }

  const from = new Date(start).getTime() / 1000
  const to = new Date(end).getTime() / 1000
  // Break lines across gaps a few samples wide, so sensor silence stays visible.
  const gapSeconds = Math.max(180, ((to - from) / 500) * 3)
  // The valves report on change and only now and then otherwise, and hold
  // their position in between, so only a long silence is worth a break.
  const VALVE_GAP_SECONDS = 3600

  return (
    <div>
      <PageHeader title="Rooms" back="/" />

      <div className="feed">
        <Thermostats />

        <section className="panel" style={{ padding: '10px 16px 12px' }}>
          <div className="seg" style={{ display: 'flex' }}>
            {[...PRESETS.map(p => [p.key, p.label]), ['custom', 'Custom']].map(([key, label]) => (
              <button
                key={key}
                className={range === key ? 'on' : ''}
                style={{ flex: 1 }}
                onClick={() => pickRange(key)}
              >
                {label}
              </button>
            ))}
          </div>

          {range === 'custom' && (
            <div className="range-custom">
              {([['From', start, 'from'], ['To', end, 'to']] as const).map(([label, value, key], i) => (
                <Fragment key={key}>
                  {i > 0 && <i>→</i>}
                  <label>
                    <small>{label}</small>
                    <input type="datetime-local" value={value} onChange={e => setBound(key, e.target.value)} />
                  </label>
                </Fragment>
              ))}
            </div>
          )}
        </section>

        {metrics.map(metric => {
          const series: ChartSeries[] = metric.rooms
            .filter(room => !off.has(`${room}:${metric.key}`))
            .map(room => {
              const entry = history.find(h => h.room === room && h.metric === metric.key)
              return {
                key: `${room}:${metric.key}`,
                label: room,
                color: ROOM_COLORS[rooms.indexOf(room) % ROOM_COLORS.length],
                points: entry?.points ?? [],
              }
            })

          return (
            <section key={metric.key} className="panel">
              <div className="panel-h"><h2>{metric.label}</h2></div>

              <div className="toggles">
                {/* The toggles are the legend: the dot carries the line's
                    colour, so the chart needs no separate key. */}
                {metric.rooms.map(room => {
                  const key = `${room}:${metric.key}`
                  const i = rooms.indexOf(room)
                  const hidden = off.has(key)
                  return (
                    <button
                      key={key}
                      className={`toggle${hidden ? ' off' : ''}`}
                      onClick={() => toggle(key)}
                    >
                      <i style={{ background: ROOM_COLORS[i % ROOM_COLORS.length] }} />
                      {room}
                    </button>
                  )
                })}
              </div>

              <div className="chart-wrap">
                {series.length === 0 ? (
                  <div className="card-dashed" style={{ padding: 24, fontSize: 13, color: 'var(--text-faint)', fontWeight: 400, cursor: 'default', marginBottom: 0 }}>
                    No rooms selected
                  </div>
                ) : (
                  <LineChart
                    series={series}
                    unit={metric.unit}
                    start={from}
                    end={to}
                    gapSeconds={metric.key === 'valve_position' ? Math.max(gapSeconds, VALVE_GAP_SECONDS) : gapSeconds}
                    // Half a degree matters; half a percent of humidity does not.
                    decimals={metric.key === 'temperature' ? 1 : 0}
                  />
                )}
              </div>
            </section>
          )
        })}

        <Lights />
      </div>
    </div>
  )
}
