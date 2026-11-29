import { useCallback, useEffect, useRef, useState } from 'react'
import { api, AssistantReply } from '../api/client'
import { Modal } from './Modal'

// Experimental: say what to change on the shopping list.
type Step = 'starting' | 'recording' | 'thinking' | 'done' | 'error'

const MAX_RECORDING_MS = 15000
// Recording stops on its own once the speaker has been quiet this long.
const SILENCE_MS = 1200
const MIN_SPEECH_MS = 300
const NO_SPEECH_MS = 8000
// How long the reply stays up if it can't be played, before the sheet closes.
const READ_MS = 2500

// iOS only plays audio and analyses the microphone for pages that started
// doing so from a tap, so both are set up from the tap that opens the sheet.
let player: HTMLAudioElement | null = null
let meter: AudioContext | null = null

export function primeAssistantAudio() {
  if (!player) player = new Audio()
  player.src = silentWav()
  player.play().catch(() => {})
  try {
    if (!meter || meter.state === 'closed') meter = new AudioContext()
    meter.resume().catch(() => {})
  } catch {
    meter = null
  }
}

// A few silent samples, to unlock the audio element.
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
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null)
  const listening = useRef<ReturnType<typeof setInterval> | null>(null)
  const closeTimer = useRef<ReturnType<typeof setTimeout> | null>(null)

  const releaseMic = useCallback(() => {
    if (timer.current) clearTimeout(timer.current)
    if (listening.current) clearInterval(listening.current)
    listening.current = null
    stream.current?.getTracks().forEach(t => t.stop())
    stream.current = null
    // Closed before the reply plays, so iOS doesn't send it to the earpiece.
    meter?.close().catch(() => {})
    meter = null
  }, [])

  // Watches the microphone level and stops once speech is followed by quiet.
  function listenForSilence(mic: MediaStream) {
    if (!meter || meter.state !== 'running') return // only the Done button, then
    const analyser = meter.createAnalyser()
    analyser.fftSize = 2048
    meter.createMediaStreamSource(mic).connect(analyser)
    const samples = new Float32Array(analyser.fftSize)
    const started = Date.now()
    let floor = 0.01
    let spoken = 0
    let quietSince = 0
    listening.current = setInterval(() => {
      analyser.getFloatTimeDomainData(samples)
      let sum = 0
      for (const x of samples) sum += x * x
      const level = Math.sqrt(sum / samples.length)
      const now = Date.now()
      if (level > Math.max(0.02, floor * 3)) {
        spoken += 100
        quietSince = 0
      } else {
        floor = floor * 0.95 + level * 0.05 // follows the room's background noise
        if (!quietSince) quietSince = now
      }
      if (spoken >= MIN_SPEECH_MS ? quietSince && now - quietSince >= SILENCE_MS : now - started >= NO_SPEECH_MS) {
        stop()
      }
    }, 100)
  }

  async function send(blob: Blob) {
    setStep('thinking')
    try {
      const res = await api.assistant.send(blob)
      setReply(res)
      setStep('done')
      if (res.changed) onChanged()
      // The sheet closes once the reply has been spoken.
      const closeLater = () => { closeTimer.current = setTimeout(onClose, READ_MS) }
      if (res.audio && player) {
        player.onended = () => onClose()
        player.src = `data:audio/mp3;base64,${res.audio}`
        player.play().catch(closeLater)
      } else {
        closeLater()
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
      listenForSilence(mic)
    } catch (e) {
      releaseMic()
      setError(window.isSecureContext ? `Microphone unavailable: ${e}` : 'The microphone needs HTTPS.')
      setStep('error')
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [releaseMic])

  function stop() {
    if (recorder.current?.state === 'recording') recorder.current.stop()
  }

  function retry() {
    primeAssistantAudio()
    start()
  }

  useEffect(() => {
    start()
    return () => {
      if (recorder.current?.state === 'recording') {
        recorder.current.onstop = null
        recorder.current.stop()
      }
      releaseMic()
      if (closeTimer.current) clearTimeout(closeTimer.current)
      if (player) {
        player.onended = null
        player.pause()
      }
    }
  }, [start, releaseMic])

  const footer =
    step === 'recording' ? (
      <button className="btn-primary" onClick={stop}>Done</button>
    ) : step === 'error' ? (
      <button className="btn-primary" onClick={retry}>Try again</button>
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
