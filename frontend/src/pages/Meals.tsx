import { useState, useEffect, useCallback } from 'react'
import { api, Meal, Recipe, toISOWeek, offsetWeek, getMondayFromWeek, formatDateRange, todayISO, dateISO } from '../api/client'
import { Modal } from '../components/Modal'
import { ChevronLeftIcon, ChevronRightIcon, PageHeader, SearchIcon } from '../components/ui'

const DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']

interface DayEntry {
  date: string
  day: string
  dateNum: number
  meal: Meal | undefined
  isToday: boolean
}

// --- Meal detail / create modal ---
interface MealModalProps {
  entry: DayEntry
  onClose: () => void
  onSaved: () => void
}

function MealModal({ entry, onClose, onSaved }: MealModalProps) {
  const [mode, setMode] = useState<'view' | 'edit'>('view')
  const [recipes, setRecipes] = useState<Recipe[]>([])
  const [search, setSearch] = useState('')
  const [selectedRecipe, setSelectedRecipe] = useState<Recipe | null>(null)
  const [checkedIds, setCheckedIds] = useState<Set<number>>(new Set())
  const [customName, setCustomName] = useState('')
  const [useCustom, setUseCustom] = useState(false)
  const [saving, setSaving] = useState(false)

  const hasExistingMeal = !!entry.meal
  const isEditing = !hasExistingMeal || mode === 'edit'

  useEffect(() => {
    if (isEditing) {
      api.recipes.list(search).then(setRecipes).catch(() => {})
    }
  }, [search, isEditing])

  function handleSelectRecipe(r: Recipe) {
    setSelectedRecipe(r)
    setCheckedIds(new Set(r.ingredients.map(i => i.id)))
  }

  function toggleIngredient(id: number) {
    setCheckedIds(prev => {
      const next = new Set(prev)
      next.has(id) ? next.delete(id) : next.add(id)
      return next
    })
  }

  async function handleSave() {
    if (!selectedRecipe && !useCustom && !customName) return
    setSaving(true)
    try {
      if (entry.meal) {
        await api.meals.delete(entry.meal.id)
      }
      await api.meals.create({
        date: entry.date,
        ...(useCustom || !selectedRecipe
          ? { custom_name: customName }
          : { recipe_id: selectedRecipe.id, ingredient_ids: [...checkedIds] }),
      })
      onSaved()
      onClose()
    } catch {
      setSaving(false)
    }
  }

  async function handleDelete() {
    if (!entry.meal) return
    setSaving(true)
    try {
      await api.meals.delete(entry.meal.id)
      onSaved()
      onClose()
    } catch {
      setSaving(false)
    }
  }

  const displayDate = new Date(entry.date + 'T12:00:00').toLocaleDateString('en-GB', {
    weekday: 'long', day: 'numeric', month: 'long',
  })

  // View mode — existing meal
  if (hasExistingMeal && mode === 'view') {
    const meal = entry.meal!
    return (
      <Modal
        title={displayDate}
        onClose={onClose}
        footer={
          <>
            <button className="btn-danger" onClick={handleDelete} disabled={saving}>Remove</button>
            <button className="btn-secondary" onClick={() => setMode('edit')}>Change</button>
          </>
        }
      >
        <p style={{ fontSize: 20, fontWeight: 700, letterSpacing: '-0.01em', marginBottom: 4 }}>
          {meal.recipe_name ?? meal.custom_name}
        </p>
      </Modal>
    )
  }

  // Edit / create mode
  return (
    <Modal
      title={displayDate}
      onClose={onClose}
      footer={
        <button
          className="btn-primary"
          onClick={handleSave}
          disabled={saving || (!selectedRecipe && !customName)}
        >
          {saving ? 'Saving…' : 'Confirm'}
        </button>
      }
    >
      {/* Toggle recipe vs custom */}
      <div style={{ display: 'flex', gap: 8, marginBottom: 16 }}>
        <button
          className={`pill ${!useCustom ? 'pill-active' : 'pill-inactive'}`}
          onClick={() => setUseCustom(false)}
        >
          Pick recipe
        </button>
        <button
          className={`pill ${useCustom ? 'pill-active' : 'pill-inactive'}`}
          onClick={() => setUseCustom(true)}
        >
          Custom
        </button>
      </div>

      {useCustom ? (
        <div className="form-group">
          <label className="form-label">What's for dinner?</label>
          <input
            className="form-input"
            placeholder="e.g. Eating out, Leftovers…"
            value={customName}
            onChange={e => setCustomName(e.target.value)}
            autoFocus
          />
        </div>
      ) : (
        <>
          {/* Recipe search */}
          <div className="search-input" style={{ marginTop: 0, marginBottom: 12 }}>
            <SearchIcon />
            <input
              placeholder="Search recipes…"
              value={search}
              onChange={e => setSearch(e.target.value)}
              autoFocus
            />
          </div>

          {/* Recipe list */}
          {!selectedRecipe && (
            <div>
              {recipes.map(r => (
                <div
                  key={r.id}
                  className="card"
                  style={{ cursor: 'pointer' }}
                  onClick={() => handleSelectRecipe(r)}
                >
                  <p style={{ fontSize: 16, fontWeight: 600 }}>{r.name}</p>
                  <p style={{ fontSize: 13, color: '#777', marginTop: 3 }}>
                    {r.ingredients.map(i => i.name).join(', ')}
                  </p>
                </div>
              ))}
              {recipes.length === 0 && (
                <p style={{ color: 'var(--text-muted)', fontSize: 14, textAlign: 'center', padding: 20 }}>
                  No recipes found
                </p>
              )}
            </div>
          )}

          {/* Selected recipe + ingredient checkboxes */}
          {selectedRecipe && (
            <div>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12 }}>
                <p style={{ fontSize: 16, fontWeight: 600 }}>{selectedRecipe.name}</p>
                <button
                  className="see-link"
                  onClick={() => setSelectedRecipe(null)}
                >
                  Change
                </button>
              </div>
              <p style={{ fontSize: 12, color: 'var(--text-secondary)', marginBottom: 8 }}>
                Which ingredients do you need?
              </p>
              {selectedRecipe.ingredients.map(ing => (
                <label key={ing.id} className="ingredient-row" style={{ cursor: 'pointer' }}>
                  <input
                    type="checkbox"
                    className="checkbox"
                    checked={checkedIds.has(ing.id)}
                    onChange={() => toggleIngredient(ing.id)}
                  />
                  <span style={{ flex: 1, fontSize: 15 }}>{ing.name}</span>
                  {ing.quantity && (
                    <span className="row-qty">
                      {ing.quantity} {ing.unit}
                    </span>
                  )}
                </label>
              ))}
            </div>
          )}
        </>
      )}
    </Modal>
  )
}

// --- Main meals page ---

export default function Meals() {
  const [week, setWeek] = useState(toISOWeek(new Date()))
  const [meals, setMeals] = useState<Meal[]>([])
  const [loading, setLoading] = useState(true)
  const [selectedEntry, setSelectedEntry] = useState<DayEntry | null>(null)

  const today = todayISO()
  const currentWeek = toISOWeek(new Date())
  const isCurrentWeek = week === currentWeek
  const monday = getMondayFromWeek(week)

  const days: DayEntry[] = DAYS.map((day, i) => {
    const d = new Date(monday)
    d.setDate(monday.getDate() + i)
    const date = dateISO(d)
    return {
      date,
      day,
      dateNum: d.getDate(),
      meal: meals.find(m => m.date === date),
      isToday: date === today,
    }
  })

  const loadMeals = useCallback(() => {
    setLoading(true)
    api.meals.list(week).then(m => { setMeals(m); setLoading(false) }).catch(() => setLoading(false))
  }, [week])

  useEffect(() => { loadMeals() }, [loadMeals])

  return (
    <div>
      <PageHeader
        title={isCurrentWeek ? 'This week' : formatDateRange(monday)}
        subtitle={isCurrentWeek ? formatDateRange(monday) : undefined}
      >
        {!isCurrentWeek && (
          <button className="pill" style={{ padding: '5px 12px', fontSize: 13 }} onClick={() => setWeek(currentWeek)}>Today</button>
        )}
        <button className="nav-btn" aria-label="Previous week" onClick={() => setWeek(w => offsetWeek(w, -1))}>
          <ChevronLeftIcon />
        </button>
        <button className="nav-btn" aria-label="Next week" onClick={() => setWeek(w => offsetWeek(w, 1))}>
          <ChevronRightIcon />
        </button>
      </PageHeader>

      <div className="feed">
        {loading ? (
          <div className="loading">Loading…</div>
        ) : (
          <div className="week-list">
            {days.map(entry => {
              const { day, dateNum, meal, isToday } = entry
              const mealLabel = meal?.recipe_name ?? meal?.custom_name
              const isCustom = !!meal && !meal.recipe_id && !!meal.custom_name
              return (
                <div
                  key={entry.date}
                  className={`wd clickable${isToday ? ' today' : ''}`}
                  onClick={() => setSelectedEntry(entry)}
                >
                  <div className="wd-date"><small>{day}</small><b>{dateNum}</b></div>
                  {meal ? (
                    <>
                      <span className={`wd-meal${isCustom ? ' custom' : ''}`}>{mealLabel}</span>
                      <span className="wd-chev"><ChevronRightIcon size={16} /></span>
                    </>
                  ) : (
                    <span className="wd-meal plan">+ Plan dinner</span>
                  )}
                </div>
              )
            })}
          </div>
        )}
      </div>

      {selectedEntry && (
        <MealModal
          entry={selectedEntry}
          onClose={() => setSelectedEntry(null)}
          onSaved={loadMeals}
        />
      )}
    </div>
  )
}

