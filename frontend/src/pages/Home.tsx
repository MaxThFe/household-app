import { useState, useEffect, useCallback } from 'react'
import { useNavigate } from 'react-router-dom'
import { api, CalendarEvent, Meal, SensorReading, ShoppingItem, SpendingMonth, Task, ThermostatState, isTaskDue, toISOWeek, todayISO, dateISO, greeting } from '../api/client'
import { SettingsSidebar } from '../components/SettingsSidebar'
import { TaskRow, useTaskCompletion } from '../components/TaskRow'
import { PageHeader, ShiftBanner, VacuumIcon } from '../components/ui'

// Enough of the board to act on at a glance; the rest is one tap away.
const BOARD_LIMIT = 3

export default function Home() {
  const navigate = useNavigate()
  const today = todayISO()

  // Today plus the next 3 days; near a weekend or month end these span two
  // ISO weeks or months, so fetch by the dates themselves, not the current week.
  const days = Array.from({ length: 4 }, (_, i) => {
    const d = new Date()
    d.setDate(d.getDate() + i)
    return d
  })
  const lastDay = dateISO(days[3])
  const weeks = [...new Set(days.map(toISOWeek))]

  const [meals, setMeals] = useState<Meal[]>([])
  const [events, setEvents] = useState<CalendarEvent[]>([])
  const [shopping, setShopping] = useState<ShoppingItem[]>([])
  const [sensors, setSensors] = useState<SensorReading[]>([])
  const [thermostats, setThermostats] = useState<ThermostatState[]>([])
  const [tasks, setTasks] = useState<Task[]>([])
  const [spending, setSpending] = useState<SpendingMonth[]>([])
  const [showSettings, setShowSettings] = useState(false)

  // Tasks reload on their own after a tick-off, so they are not part of the
  // one-shot fetch below.
  const loadTasks = useCallback(() => {
    api.tasks.list().then(setTasks).catch(() => {})
  }, [])

  useEffect(() => { loadTasks() }, [loadTasks])

  const { pendingIds, check, toastNode } = useTaskCompletion(loadTasks)

  useEffect(() => {
    Promise.all([
      Promise.all(weeks.map(w => api.meals.list(w))),
      api.calendar.list({ start: today, end: lastDay }),
      api.shopping.list(),
    ]).then(([m, e, s]) => {
      setMeals(m.flat())
      setEvents(e)
      setShopping(Object.values(s.categories).flat())
    }).catch(() => {})
  }, [today])

  useEffect(() => {
    api.spending.months().then(r => setSpending(r.months)).catch(() => {})
  }, [])

  // Sensor readings go stale quickly, so keep them ticking over on their own.
  useEffect(() => {
    const load = () => {
      api.sensors.list().then(setSensors).catch(() => {})
      api.thermostats.list().then(setThermostats).catch(() => {})
    }
    load()
    const id = setInterval(load, 60_000)
    return () => clearInterval(id)
  }, [])

  const todayEvents = events.filter(e => e.date === today)
  const todayShift = todayEvents.find(e => e.source === 'ics')
  const todayMeal = meals.find(m => m.date === today)

  // Next 3 days after today
  const upcoming = days.slice(1).map(d => {
    const date = dateISO(d)
    const meal = meals.find(m => m.date === date)
    const shift = events.find(e => e.date === date && e.source === 'ics')
    return { date, meal, shift, day: d.toLocaleDateString('en-GB', { weekday: 'short' }) }
  })

  const shoppingPreview = shopping.slice(0, 4)
  const shoppingExtra = shopping.length > 4 ? shopping.length - 4 : 0

  // Recurring chores only surface here once they are wanted again.
  const dueTasks = tasks.filter(t => isTaskDue(t))
  const taskPreview = dueTasks.slice(0, BOARD_LIMIT)
  const taskExtra = dueTasks.length - taskPreview.length

  const thisMonth = today.slice(0, 7)
  const monthSpend = spending.filter(m => m.month === thisMonth).reduce((sum, m) => sum + m.total_cents, 0)
  const monthName = new Date().toLocaleDateString('en-GB', { month: 'long' })

  const todayFormatted = new Date().toLocaleDateString('en-GB', {
    weekday: 'long', day: 'numeric', month: 'long',
  })

  const tiles = [
    { date: today, label: 'Today', meal: todayMeal, shift: todayShift as CalendarEvent | undefined, isToday: true },
    ...upcoming.slice(0, 2).map((u, i) => ({
      date: u.date,
      label: i === 0 ? 'Tomorrow' : new Date(u.date + 'T12:00:00').toLocaleDateString('en-GB', { weekday: 'long' }),
      meal: u.meal,
      shift: u.shift,
      isToday: false,
    })),
  ]

  return (
    <div>
      <PageHeader title={greeting()} subtitle={todayFormatted}>
        <button className="soft-btn" aria-label="Larry's schedule" onClick={() => setShowSettings(true)}>
          <VacuumIcon />
          <span>Larry</span>
        </button>
      </PageHeader>

      {showSettings && <SettingsSidebar onClose={() => setShowSettings(false)} />}

      <div className="feed">

        {/* Today's shift and the dinners coming up */}
        <div className="panel" style={{ padding: '16px 16px 14px', display: 'flex', flexDirection: 'column', gap: 12 }}>
          {todayShift && <ShiftBanner who="Margaux" title={todayShift.title} />}
          <div className="meal-tiles">
            {tiles.map(t => {
              const name = t.meal ? (t.meal.recipe_name ?? t.meal.custom_name) : null
              return (
                <div key={t.date} className={`meal-tile${t.isToday ? ' today' : ''}`} onClick={() => navigate('/meals')}>
                  <b>{t.label}</b>
                  {t.shift && <small style={{ marginTop: 2 }}>{t.shift.title || 'Shift'}</small>}
                  {name
                    ? <p>{name}</p>
                    : t.isToday
                      ? <p style={{ color: 'var(--accent)' }}>+ Plan dinner</p>
                      : <p className="muted">No plan</p>}
                </div>
              )
            })}
          </div>
        </div>

        {/* Room climate */}
        {sensors.length > 0 && (
          <section className="panel">
            <div className="panel-h">
              <h2>Rooms</h2>
              <span className="see-link" onClick={() => navigate('/rooms')}>History</span>
            </div>
            <div className="room-tiles" style={{ gridTemplateColumns: `repeat(${sensors.length}, minmax(0, 1fr))` }}>
              {sensors.map(sensor => (
                <div key={sensor.mac} className="room-tile" onClick={() => navigate('/rooms')}>
                  <span className="n">{sensor.room}</span>
                  <span className="temp" style={{ color: sensor.stale ? 'var(--text-faint)' : undefined }}>
                    {sensor.temperature !== null ? `${sensor.temperature.toFixed(1)}°` : '–'}
                  </span>
                  <span className="facts">
                    <span>
                      <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                        <path d="M12 3s6 6.5 6 11a6 6 0 0 1-12 0c0-4.5 6-11 6-11z" />
                      </svg>
                      {sensor.humidity !== null ? `${Math.round(sensor.humidity)}%` : '–'}
                    </span>
                    {(() => {
                      // The heating setpoint, for rooms with a valve.
                      const target = thermostats.find(t => t.room === sensor.room)?.target_temperature
                      return target != null && (
                        <span>
                          <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinejoin="round">
                            <path d="M12 3c1 4 5 5.5 5 10a5 5 0 0 1-10 0c0-2.5 1.5-3.5 2-5 1 1.5 2 2 2 2s-1-4 1-7z" />
                          </svg>
                          {Number.isInteger(target) ? target : target.toFixed(1)}°
                        </span>
                      )
                    })()}
                    {sensor.battery != null && sensor.battery < 5 && (
                      <span style={{ color: 'var(--accent-red)' }}>battery {sensor.battery}%</span>
                    )}
                  </span>
                </div>
              ))}
            </div>
          </section>
        )}

        {/* Task board */}
        <section className="panel">
          <div className="panel-h">
            <h2>Tasks</h2>
            <span className="see-link" onClick={() => navigate('/tasks')}>See all</span>
          </div>
          {taskPreview.length === 0 ? (
            <div className="list-card">
              <div className="list-row" style={{ cursor: 'pointer' }} onClick={() => navigate('/tasks')}>
                <span style={{ flex: 1, color: 'var(--text-faint)' }}>Nothing to do</span>
                <span className="see-link">+ Add a task</span>
              </div>
            </div>
          ) : (
            <div className="list-card">
              {taskPreview.map(task => (
                <TaskRow
                  key={task.id}
                  task={task}
                  pending={pendingIds.has(task.id)}
                  onCheck={check}
                  // The board is for ticking off; editing lives on the page.
                  onEdit={() => navigate('/tasks')}
                />
              ))}
              {taskExtra > 0 && (
                <div
                  className="list-row"
                  style={{ cursor: 'pointer', fontSize: 13, color: 'var(--text-muted)' }}
                  onClick={() => navigate('/tasks')}
                >
                  +{taskExtra} more
                </div>
              )}
            </div>
          )}
        </section>

        {/* Grocery spending, once any receipts have come in */}
        {spending.length > 0 && (
          <section className="panel panel-clickable" onClick={() => navigate('/spending')}>
            <div className="panel-h">
              <h2>Groceries</h2>
              <span className="see-link">See all</span>
            </div>
            <div className="panel-body">
              <span style={{ fontSize: 22, fontWeight: 600, letterSpacing: '-0.01em' }}>
                {new Intl.NumberFormat('nl-NL', { style: 'currency', currency: 'EUR' }).format(monthSpend / 100)}
              </span>
              <span className="meta"> in {monthName}</span>
            </div>
          </section>
        )}

        {/* Shopping preview */}
        {shopping.length > 0 && (
          <section className="panel">
            <div className="panel-h">
              <h2>Shopping list</h2>
              <span className="see-link" onClick={() => navigate('/shopping')}>See all</span>
            </div>
            <div className="list-card" style={{ cursor: 'pointer' }} onClick={() => navigate('/shopping')}>
              {shoppingPreview.map(item => (
                <div key={item.id} className="list-row">
                  <span style={{ flex: 1, minWidth: 0 }}>{item.name}</span>
                  {item.quantity != null && (
                    <span className="row-qty">{item.quantity}{item.unit ? ` ${item.unit}` : ''}</span>
                  )}
                </div>
              ))}
              {shoppingExtra > 0 && (
                <div className="list-row" style={{ fontSize: 13, color: 'var(--text-muted)' }}>+{shoppingExtra} more</div>
              )}
            </div>
          </section>
        )}

      </div>

      {toastNode}
    </div>
  )
}
