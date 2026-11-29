import { useCallback, useEffect, useRef, useState } from 'react'
import { api, AssistantReply } from '../api/client'
import { Modal } from './Modal'

// Experimental: say what to change on the shopping list.
type Step = 'starting' | 'recording' | 'thinking' | 'done' | 'error'

const MAX_RECORDING_MS = 15000

// A few silent samples, played from the tap that stops the recording, so iOS
// lets the same audio element speak the reply once it arrives.
function silentWav(): string {
  const samples = 8
  const buffer = new ArrayBuffer(44 + samples * 2)
  const v = new DataView(buffer)
  const text = (at: number, s: string) => [...s].forEach((c, i) => v.setUint8(at + i, c.charCodeAt(0)))
  text(0, 'RIFF'); v.setUint32(4, 36 + samples * 2, true); text(8, 'WAVE')
  text(12, 'fmt '); v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 1, true)
  v.setUint32(24, 8000, true); v.setUint32(28, 16000, true); v.setUint16(32, 2, true); v.setUint16(34, 16, true)
  text(36, 'data'); v.setUint32(40, samples * 2, true)
  return 'data:audio/wav;base64,' + btoa(String.fromCharCode(...new Uint8Array(buffer)))
}

export function AssistantSheet({ onClose, onChanged }: { onClose: () => void; onChanged: () => void }) {
  const [step, setStep] = useState<Step>('starting')
  const [reply, setReply] = useState<AssistantReply | null>(null)
  const [error, setError] = useState('')
  const recorder = useRef<MediaRecorder | null>(null)
  const stream = useRef<MediaStream | null>(null)
  const chunks = useRef<Blob[]>([])
  const audio = useRef<HTMLAudioElement | null>(null)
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
      if (res.audio && audio.current) {
        audio.current.src = `data:audio/mp3;base64,${res.audio}`
        audio.current.play().catch(() => {})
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
    if (!audio.current) {
      audio.current = new Audio(silentWav())
      audio.current.play().catch(() => {})
    }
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
      audio.current?.pause()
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
