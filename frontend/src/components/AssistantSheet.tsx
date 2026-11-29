import { useCallback, useEffect, useRef, useState } from 'react'
import { api, AssistantReply } from '../api/client'
import { Modal } from './Modal'

// Experimental: say what to change on the shopping list.
type Step = 'starting' | 'recording' | 'thinking' | 'done' | 'error'

const MAX_RECORDING_MS = 15000

// Plays the spoken reply as it streams in: each chunk of 16-bit PCM is queued
// straight after the one before, so the first words play within a moment.
async function playStream(ctx: AudioContext, res: Response) {
  if (!res.ok || !res.body) return
  const rate = Number(res.headers.get('X-Sample-Rate')) || 24000
  const reader = res.body.getReader()
  let at = ctx.currentTime + 0.1
  let carry: Uint8Array | null = null
  for (;;) {
    const { done, value } = await reader.read()
    if (done || ctx.state === 'closed') break
    let bytes = value
    if (carry) {
      bytes = new Uint8Array(carry.length + value.length)
      bytes.set(carry)
      bytes.set(value, carry.length)
      carry = null
    }
    if (bytes.length % 2) {
      carry = bytes.slice(-1)
      bytes = bytes.slice(0, -1)
    }
    if (!bytes.length) continue
    const samples = new DataView(bytes.buffer, bytes.byteOffset, bytes.length)
    const buffer = ctx.createBuffer(1, bytes.length / 2, rate)
    const channel = buffer.getChannelData(0)
    for (let i = 0; i < channel.length; i++) channel[i] = samples.getInt16(i * 2, true) / 32768
    const source = ctx.createBufferSource()
    source.buffer = buffer
    source.connect(ctx.destination)
    at = Math.max(at, ctx.currentTime + 0.02)
    source.start(at)
    at += buffer.duration
  }
}

export function AssistantSheet({ onClose, onChanged }: { onClose: () => void; onChanged: () => void }) {
  const [step, setStep] = useState<Step>('starting')
  const [reply, setReply] = useState<AssistantReply | null>(null)
  const [error, setError] = useState('')
  const recorder = useRef<MediaRecorder | null>(null)
  const stream = useRef<MediaStream | null>(null)
  const chunks = useRef<Blob[]>([])
  const audio = useRef<AudioContext | null>(null)
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null)

  const releaseMic = useCallback(() => {
    if (timer.current) clearTimeout(timer.current)
    stream.current?.getTracks().forEach(t => t.stop())
    stream.current = null
  }, [])

  async function send(blob: Blob) {
    setStep('thinking')
    try {
      const res = await api.assistant.send(blob)
      setReply(res)
      setStep('done')
      if (res.changed) onChanged()
      if (res.reply && audio.current) {
        const ctx = audio.current
        api.assistant.speech(res.reply).then(r => playStream(ctx, r)).catch(() => {})
      }
    } catch (e) {
      setError(String(e))
      setStep('error')
    }
  }

  const start = useCallback(async () => {
    setStep('starting')
    setReply(null)
    setError('')
    try {
      const mic = await navigator.mediaDevices.getUserMedia({ audio: true })
      stream.current = mic
      const rec = new MediaRecorder(mic)
      chunks.current = []
      rec.ondataavailable = e => { if (e.data.size) chunks.current.push(e.data) }
      rec.onstop = () => {
        releaseMic()
        send(new Blob(chunks.current, { type: rec.mimeType }))
      }
      recorder.current = rec
      rec.start()
      setStep('recording')
      timer.current = setTimeout(() => stop(), MAX_RECORDING_MS)
    } catch (e) {
      releaseMic()
      setError(window.isSecureContext ? `Microphone unavailable: ${e}` : 'The microphone needs HTTPS.')
      setStep('error')
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [releaseMic])

  function stop() {
    // Made from this tap, so iOS lets it play the reply later.
    if (!audio.current) audio.current = new AudioContext()
    audio.current.resume().catch(() => {})
    if (recorder.current?.state === 'recording') recorder.current.stop()
  }

  useEffect(() => {
    start()
    return () => {
      if (recorder.current?.state === 'recording') {
        recorder.current.onstop = null
        recorder.current.stop()
      }
      releaseMic()
      audio.current?.close().catch(() => {})
      audio.current = null
    }
  }, [start, releaseMic])

  const footer =
    step === 'recording' ? (
      <button className="btn-primary" onClick={stop}>Done</button>
    ) : step === 'done' || step === 'error' ? (
      <button className="btn-primary" onClick={start}>Ask again</button>
    ) : undefined

  return (
    <Modal title="Assistant" onClose={onClose} footer={footer}>
      <div style={{ minHeight: 120, display: 'flex', flexDirection: 'column', gap: 12, justifyContent: 'center' }}>
        {step === 'starting' && <p style={{ color: 'var(--text-secondary)' }}>Opening the microphone…</p>}
        {step === 'recording' && (
          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            <span className="assistant-rec-dot" />
            <span>Listening… say what to add, change or remove.</span>
          </div>
        )}
        {step === 'thinking' && <p style={{ color: 'var(--text-secondary)' }}>Thinking…</p>}
        {step === 'done' && reply && (
          <>
            <p style={{ fontSize: 13, color: 'var(--text-secondary)' }}>“{reply.transcript || '…'}”</p>
            <p style={{ fontSize: 16 }}>{reply.reply}</p>
            {reply.actions.length > 0 && (
              <ul style={{ fontSize: 13, color: 'var(--text-secondary)', paddingLeft: 18 }}>
                {reply.actions.map((a, i) => <li key={i}>{a}</li>)}
              </ul>
            )}
          </>
        )}
        {step === 'error' && <p style={{ color: 'var(--accent-red)', fontSize: 14 }}>{error}</p>}
      </div>
    </Modal>
  )
}
