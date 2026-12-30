import { useState, useEffect, useCallback } from 'react'
import { api, CalendarEvent, Vacation, toISOWeek, offsetWeek, getMondayFromWeek, formatDateRange, todayISO, dateISO } from '../api/client'
import { useAuth } from '../App'
import { Modal } from '../components/Modal'
import { ChevronLeftIcon, ChevronRightIcon, PageHeader, PlusIcon, ShiftChip } from '../components/ui'

const DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']
const VACATION_COLOR = '#C27C2C'

function formatAt(at: string) {
  const d = new Date(at)
  return `${d.toLocaleDateString(undefined, { weekday: 'short', day: 'numeric', month: 'short' })} ${at.slice(11, 16)}`
}

function VacationRow({ vacation, date, onClick }: { vacation: Vacation; date: string; onClick: () => void }) {
  const leaves = vacation.start_at.slice(0, 10) === date
  const returns = vacation.end_at.slice(0, 10) === date
  const detail = leaves && returns
    ? `${vacation.start_at.slice(11)} – ${vacation.end_at.slice(11)}`
    : leaves ? `leaving ${vacation.start_at.slice(11)}`
    : returns ? `back ${vacation.end_at.slice(11)}`
    : null
  return (
    <div className="calendar-event-row" onClick={onClick} style={{ cursor: 'pointer' }}>
      <div className="shift-dot-sm" style={{ background: VACATION_COLOR }} />
      <span>
        Vacation
        {detail && <span className="time"> {detail}</span>}
      </span>
    </div>
  )
}

// --- Vacation modal (add + view/cancel) ---
interface VacationModalProps {
  vacation?: Vacation
  initialDate?: string
  onClose: () => void
  onSaved: () => void
  header?: React.ReactNode
}

function VacationModal({ vacation, initialDate, onClose, onSaved, header }: VacationModalProps) {
  const [startDate, setStartDate] = useState(initialDate ?? todayISO())
  const [startTime, setStartTime] = useState('10:00')
  const [endDate, setEndDate] = useState(initialDate ?? todayISO())
  const [endTime, setEndTime] = useState('18:00')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  const startAt = `${startDate}T${startTime}`
  const endAt = `${endDate}T${endTime}`
  const valid = !!startDate && !!startTime && !!endDate && !!endTime && endAt > startAt

  async function handleSave() {
    if (!valid) return
    setBusy(true)
    setError('')
    try {
      await api.vacations.create(startAt, endAt)
      onSaved()
      onClose()
    } catch (e) {
      setError(String(e).includes('409') ? 'Overlaps another vacation' : 'Could not save')
      setBusy(false)
    }
  }

  const ongoing = vacation && new Date(vacation.start_at) <= new Date() && new Date(vacation.end_at) > new Date()

  async function handleDelete() {
    if (!vacation) return
    if (!confirm(ongoing ? 'End the vacation now? The heating goes back on right away.' : 'Delete this vacation?')) return
    setBusy(true)
    try {
      await api.vacations.delete(vacation.id)
      onSaved()
      onClose()
    } catch {
      setBusy(false)
    }
  }

  if (vacation) {
    return (
      <Modal
        title="Vacation"
        onClose={onClose}
        footer={
          <button className="btn-danger" onClick={handleDelete} disabled={busy}>
            {ongoing ? 'End now' : 'Delete'}
          </button>
        }
      >
        <p style={{ fontSize: 15, margin: '0 0 6px' }}>Leaving {formatAt(vacation.start_at)}</p>
        <p style={{ fontSize: 15, margin: 0 }}>Back {formatAt(vacation.end_at)}</p>
      </Modal>
    )
  }

  return (
    <Modal
      title="Add vacation"
      onClose={onClose}
      footer={
        <button className="btn-primary" onClick={handleSave} disabled={busy || !valid}>
          {busy ? 'Saving…' : 'Add vacation'}
        </button>
      }
    >
      {header}
      <div style={{ display: 'flex', gap: 12 }}>
        <div className="form-group" style={{ flex: 2 }}>
          <label className="form-label">Leaving</label>
          <input className="form-input" type="date" value={startDate} onChange={e => { setStartDate(e.target.value); if (endDate < e.target.value) setEndDate(e.target.value) }} />
        </div>
        <div className="form-group" style={{ flex: 1 }}>
          <label className="form-label">At</label>
          <input className="form-input" type="time" value={startTime} onChange={e => setStartTime(e.target.value)} />
        </div>
      </div>
      <div style={{ display: 'flex', gap: 12 }}>
        <div className="form-group" style={{ flex: 2 }}>
          <label className="form-label">Back</label>
          <input className="form-input" type="date" value={endDate} min={startDate} onChange={e => setEndDate(e.target.value)} />
        </div>
        <div className="form-group" style={{ flex: 1 }}>
          <label className="form-label">At</label>
          <input className="form-input" type="time" value={endTime} onChange={e => setEndTime(e.target.value)} />
        </div>
      </div>
      <p className="wd-none" style={{ margin: 0 }}>
        No vacuuming and heating at 12 °C while away, and the living room lights on from 8 to 11 pm. The heating comes back on 4 h and the vacuum runs 3 h before you're back.
      </p>
      {error && <p style={{ color: 'var(--danger, #c0392b)', fontSize: 14, marginTop: 8 }}>{error}</p>}
    </Modal>
  )
}

function KindSwitch({ kind, onChange }: { kind: 'event' | 'vacation'; onChange: (k: 'event' | 'vacation') => void }) {
  return (
    <div className="seg" style={{ display: 'flex', marginBottom: 16 }}>
      <button style={{ flex: 1 }} className={kind === 'event' ? 'on' : ''} onClick={() => onChange('event')}>Event</button>
      <button style={{ flex: 1 }} className={kind === 'vacation' ? 'on' : ''} onClick={() => onChange('vacation')}>Vacation</button>
    </div>
  )
}

function EventRow({ event, onClick }: { event: CalendarEvent; onClick?: () => void }) {
  const isManual = event.source === 'manual'
  if (event.source === 'ics') return <ShiftChip title={event.title} />
  return (
    <div
      className="calendar-event-row"
      onClick={isManual ? onClick : undefined}
      style={isManual && onClick ? { cursor: 'pointer' } : undefined}
    >
      <div className="shift-dot-sm" style={{ background: event.color }} />
      <span>
        {event.title}
        {event.start_time && (
          <span className="time">
            {' '}{event.start_time}{event.end_time ? ` – ${event.end_time}` : ''}
          </span>
        )}
      </span>
    </div>
  )
}

// --- Event modal (add + edit) ---
interface EventModalProps {
  event?: CalendarEvent
  initialDate?: string
  onClose: () => void
  onSaved: () => void
  header?: React.ReactNode
}

function EventModal({ event, initialDate, onClose, onSaved, header }: EventModalProps) {
  const [title, setTitle] = useState(event?.title ?? '')
  const [date, setDate] = useState(event?.date ?? initialDate ?? todayISO())
  const [startTime, setStartTime] = useState(event?.start_time ?? '')
  const [endTime, setEndTime] = useState(event?.end_time ?? '')
  const [allDay, setAllDay] = useState(event ? event.all_day === 1 : false)
  const [saving, setSaving] = useState(false)
  const [deleting, setDeleting] = useState(false)

  async function handleSave() {
    if (!title.trim()) return
    setSaving(true)
    const payload = {
      date,
      title: title.trim(),
      start_time: allDay ? undefined : startTime || undefined,
      end_time: allDay ? undefined : endTime || undefined,
      all_day: allDay ? 1 : 0,
    }
    try {
      if (event) {
        await api.calendar.update(event.id, payload)
      } else {
        await api.calendar.create(payload)
      }
      onSaved()
      onClose()
    } catch {
      setSaving(false)
    }
  }

  async function handleDelete() {
    if (!event || !confirm(`Delete "${event.title}"?`)) return
    setDeleting(true)
    try {
      await api.calendar.delete(event.id)
      onSaved()
      onClose()
    } catch {
      setDeleting(false)
    }
  }

  return (
    <Modal
      title={event ? 'Edit event' : 'Add event'}
      onClose={onClose}
      footer={
        <>
          {event && (
            <button className="btn-danger" onClick={handleDelete} disabled={deleting}>Delete</button>
          )}
          <button className="btn-primary" onClick={handleSave} disabled={saving || !title.trim()}>
            {saving ? 'Saving…' : event ? 'Save' : 'Add event'}
          </button>
        </>
      }
    >
      {header}
      <div className="form-group">
        <label className="form-label">Title</label>
        <input className="form-input" value={title} onChange={e => setTitle(e.target.value)} placeholder="Event name" autoFocus />
      </div>
      <div className="form-group">
        <label className="form-label">Date</label>
        <input className="form-input" type="date" value={date} onChange={e => setDate(e.target.value)} />
      </div>
      <label style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 16, cursor: 'pointer' }}>
        <input type="checkbox" checked={allDay} onChange={e => setAllDay(e.target.checked)} />
        <span style={{ fontSize: 14 }}>All day</span>
      </label>
      {!allDay && (
        <div style={{ display: 'flex', gap: 12 }}>
          <div className="form-group" style={{ flex: 1 }}>
            <label className="form-label">Start</label>
            <input className="form-input" type="time" value={startTime} onChange={e => setStartTime(e.target.value)} />
          </div>
          <div className="form-group" style={{ flex: 1 }}>
            <label className="form-label">End</label>
            <input className="form-input" type="time" value={endTime} onChange={e => setEndTime(e.target.value)} />
          </div>
        </div>
      )}
    </Modal>
  )
}

// --- Main calendar page ---

export default function CalendarPage() {
  const { config } = useAuth()
  const [week, setWeek] = useState(toISOWeek(new Date()))
  const [events, setEvents] = useState<CalendarEvent[]>([])
  const [showAddModal, setShowAddModal] = useState(false)
  const [addDate, setAddDate] = useState<string | undefined>()
  const [editingEvent, setEditingEvent] = useState<CalendarEvent | null>(null)
  const [addKind, setAddKind] = useState<'event' | 'vacation'>('event')
  const [vacations, setVacations] = useState<Vacation[]>([])
  const [openVacation, setOpenVacation] = useState<Vacation | null>(null)

  const today = todayISO()
  const user2Name = config?.user2_name ?? 'Margaux'
  const currentWeek = toISOWeek(new Date())
  const isCurrentWeek = week === currentWeek
  const monday = getMondayFromWeek(week)
  const sunday = new Date(monday)
  sunday.setDate(monday.getDate() + 6)

  const startStr = dateISO(monday)
  const endStr = dateISO(sunday)

  const loadEvents = useCallback(() => {
    api.calendar.list({ start: startStr, end: endStr })
      .then(setEvents)
      .catch(() => {})
    api.vacations.list(startStr, endStr)
      .then(setVacations)
      .catch(() => {})
  }, [startStr, endStr])

  useEffect(() => { loadEvents() }, [loadEvents])

  const days = DAYS.map((day, i) => {
    const d = new Date(monday)
    d.setDate(monday.getDate() + i)
    const date = dateISO(d)
    return {
      date,
      day,
      dateNum: d.getDate(),
      isToday: date === today,
      events: events.filter(e => e.date === date),
      vacations: vacations.filter(v => v.start_at.slice(0, 10) <= date && v.end_at.slice(0, 10) >= date),
    }
  })

  return (
    <div>
      <PageHeader title="Calendar" subtitle={formatDateRange(monday)}>
        {!isCurrentWeek && (
          <button className="pill" style={{ padding: '5px 12px', fontSize: 13 }} onClick={() => setWeek(currentWeek)}>Today</button>
        )}
        <button className="nav-btn" aria-label="Previous week" onClick={() => setWeek(w => offsetWeek(w, -1))}>
          <ChevronLeftIcon />
        </button>
        <button className="nav-btn" aria-label="Next week" onClick={() => setWeek(w => offsetWeek(w, 1))}>
          <ChevronRightIcon />
        </button>
        <button className="add-btn" aria-label="Add event" onClick={() => { setAddDate(undefined); setAddKind('event'); setShowAddModal(true) }}>
          <PlusIcon />
        </button>
      </PageHeader>

      <div className="feed">
        <div className="week-list">
          {days.map(({ date, day, dateNum, isToday, events: dayEvents, vacations: dayVacations }) => (
            <div key={date} className={`wd${isToday ? ' today' : ''}`}>
              <div className="wd-date"><small>{day}</small><b>{dateNum}</b></div>
              <div className="wd-events">
                {dayVacations.map(v => (
                  <VacationRow key={`v${v.id}`} vacation={v} date={date} onClick={() => setOpenVacation(v)} />
                ))}
                {dayEvents.map(e => <EventRow key={e.id} event={e} onClick={() => setEditingEvent(e)} />)}
                {dayEvents.length === 0 && dayVacations.length === 0 && <span className="wd-none">Nothing planned</span>}
              </div>
            </div>
          ))}
        </div>

        {/* Legend */}
        <div className="legend">
          <span><i style={{ background: 'var(--bg-active)' }} />Shifts</span>
          <span><i style={{ background: '#2F8F8A' }} />{user2Name}</span>
          <span><i style={{ background: '#534AB7' }} />{config?.user1_name ?? 'Max'}</span>
          <span><i style={{ background: VACATION_COLOR }} />Vacation</span>
        </div>
      </div>

      {showAddModal && (addKind === 'event' ? (
        <EventModal
          initialDate={addDate}
          onClose={() => setShowAddModal(false)}
          onSaved={loadEvents}
          header={<KindSwitch kind={addKind} onChange={setAddKind} />}
        />
      ) : (
        <VacationModal
          initialDate={addDate}
          onClose={() => setShowAddModal(false)}
          onSaved={loadEvents}
          header={<KindSwitch kind={addKind} onChange={setAddKind} />}
        />
      ))}

      {openVacation && (
        <VacationModal
          vacation={openVacation}
          onClose={() => setOpenVacation(null)}
          onSaved={loadEvents}
        />
      )}

      {editingEvent && (
        <EventModal
          event={editingEvent}
          onClose={() => setEditingEvent(null)}
          onSaved={loadEvents}
        />
      )}
    </div>
  )
}


