import { useCallback, useEffect, useRef, useState } from 'react'
import { getUser } from '../api/client'
import { Modal } from './Modal'

// Experimental: say what to change on the shopping list, to a live
// speech-to-speech model. Audio goes both ways over a WebSocket as 16-bit mono
// PCM at 24 kHz; see backend/app/services/assistant.py for the protocol.
type Step = 'connecting' | 'listening' | 'hearing' | 'replying' | 'error'
type Line = { who: 'you' | 'assistant'; text: string }

const RATE = 24000
// The sheet closes this long after the reply has played, or when nothing
// has been said for NO_SPEECH_MS.
const DONE_MS = 1500
const NO_SPEECH_MS = 10000
// Up to ~15 s of speech is held while the connection opens.
const MAX_PENDING = 375
// The microphone stays muted while the reply plays, and a little after, so
// the model doesn't hear itself on phones without good echo cancellation.
const ECHO_TAIL_S = 0.3

// iOS only runs audio for pages that started it from a tap, so the context is
// created by the tap that opens the sheet.
let ctx: AudioContext | null = null

export function primeAssistantAudio() {
  try {
    if (!ctx || ctx.state === 'closed') ctx = new AudioContext()
    ctx.resume().catch(() => {})
  } catch {
    ctx = null
  }
}

// Downsamples the microphone to 24 kHz 16-bit PCM in ~40 ms chunks.
const CAPTURE_WORKLET = `
class Capture extends AudioWorkletProcessor {
  constructor() {
    super()
    this.step = sampleRate / ${RATE}
    this.pos = 0
    this.out = new Int16Array(960)
    this.n = 0
  }
  process(inputs) {
    const input = inputs[0][0]
    if (!input) return true
    while (this.pos < input.length) {
      const i = Math.floor(this.pos)
      const f = this.pos - i
      const a = input[i], b = i + 1 < input.length ? input[i + 1] : a
      const x = Math.max(-1, Math.min(1, a + (b - a) * f))
      this.out[this.n++] = x < 0 ? x * 0x8000 : x * 0x7fff
      if (this.n === this.out.length) {
        this.port.postMessage(this.out.buffer, [this.out.buffer])
        this.out = new Int16Array(960)
        this.n = 0
      }
      this.pos += this.step
    }
    this.pos -= input.length
    return true
  }
}
registerProcessor('capture', Capture)
`

export function AssistantSheet({ onClose, onChanged }: { onClose: () => void; onChanged: () => void }) {
  const [step, setStep] = useState<Step>('connecting')
  const [lines, setLines] = useState<Line[]>([])
  const [actions, setActions] = useState<string[]>([])
  const [error, setError] = useState('')
  const socket = useRef<WebSocket | null>(null)
  const mic = useRef<MediaStream | null>(null)
  const nodes = useRef<AudioNode[]>([])
  const playEnd = useRef(0)
  const playing = useRef<AudioBufferSourceNode[]>([])
  const idle = useRef<ReturnType<typeof setTimeout> | null>(null)
  const turnDone = useRef(false)
  // Kept in refs so a re-render of the page doesn't reconnect.
  const handlers = useRef({ onClose, onChanged })
  handlers.current = { onClose, onChanged }

  const closeAfter = useCallback((ms: number) => {
    if (idle.current) clearTimeout(idle.current)
    idle.current = setTimeout(() => handlers.current.onClose(), ms)
  }, [])

  const stopIdle = () => {
    if (idle.current) clearTimeout(idle.current)
    idle.current = null
  }

  const hangUp = useCallback(() => {
    stopIdle()
    const ws = socket.current
    socket.current = null
    if (ws) {
      ws.onmessage = ws.onclose = ws.onerror = null
      if (ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ type: 'end' }))
      ws.close()
    }
    mic.current?.getTracks().forEach(t => t.stop())
    mic.current = null
    nodes.current.forEach(n => n.disconnect())
    nodes.current = []
    playing.current.forEach(s => { try { s.stop() } catch { /* already ended */ } })
    playing.current = []
  }, [])

  // Queues a chunk of the reply right after the previous one.
  function play(data: ArrayBuffer) {
    if (!ctx) return
    const pcm = new Int16Array(data)
    const buffer = ctx.createBuffer(1, pcm.length, RATE)
    const channel = buffer.getChannelData(0)
    for (let i = 0; i < pcm.length; i++) channel[i] = pcm[i] / 0x8000
    const source = ctx.createBufferSource()
    source.buffer = buffer
    source.connect(ctx.destination)
    const at = Math.max(ctx.currentTime + 0.05, playEnd.current)
    source.start(at)
    playEnd.current = at + buffer.duration
    playing.current.push(source)
    source.onended = () => {
      playing.current = playing.current.filter(s => s !== source)
      afterReply()
    }
  }

  // One question, one answer: once the reply has played, the sheet closes.
  function afterReply() {
    if (!turnDone.current || playing.current.length) return
    hangUp()
    closeAfter(DONE_MS)
  }

  const start = useCallback(async () => {
    hangUp()
    setStep('connecting')
    setLines([])
    setActions([])
    setError('')
    turnDone.current = false

    // The connection to the model takes a moment, so it opens alongside the
    // microphone; anything said before it is ready waits here and goes after.
    const scheme = location.protocol === 'https:' ? 'wss' : 'ws'
    const ws = new WebSocket(`${scheme}://${location.host}/api/v1/assistant/live?user=${encodeURIComponent(getUser())}`)
    ws.binaryType = 'arraybuffer'
    socket.current = ws
    let ready = false
    const pending: ArrayBuffer[] = []

    ws.onmessage = e => {
      if (typeof e.data !== 'string') {
        play(e.data)
        setStep('replying')
        return
      }
      const msg = JSON.parse(e.data)
      switch (msg.type) {
        case 'ready':
          ready = true
          pending.splice(0).forEach(chunk => ws.send(chunk))
          break
        case 'speech':
          stopIdle()
          setStep('hearing')
          break
        case 'transcript':
          if (msg.text) setLines(l => [...l, { who: 'you', text: msg.text }])
          break
        case 'reply':
          if (msg.text) setLines(l => [...l, { who: 'assistant', text: msg.text }])
          break
        case 'actions':
          setActions(a => [...a, ...msg.actions])
          handlers.current.onChanged()
          break
        case 'turn_done':
          turnDone.current = true
          afterReply()
          break
        case 'error':
          setError(msg.message)
          break
      }
    }
    ws.onclose = e => {
      if (socket.current !== ws) return
      socket.current = null
      if (e.code === 4401) { setError('Unknown user.'); setStep('error'); return }
      if (e.code === 4503) { setError('The live assistant is not configured.'); setStep('error'); return }
      // The session ended on the server (time limit or failure); finish the reply first.
      const left = ctx ? Math.max(0, playEnd.current - ctx.currentTime) * 1000 : 0
      closeAfter(left + 1500)
    }
    ws.onerror = () => {
      setError('Could not reach the assistant.')
      setStep('error')
    }

    try {
      if (!ctx || ctx.state === 'closed') ctx = new AudioContext()
      const url = URL.createObjectURL(new Blob([CAPTURE_WORKLET], { type: 'application/javascript' }))
      const [stream] = await Promise.all([
        navigator.mediaDevices.getUserMedia({
          audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
        }),
        ctx.resume(),
        ctx.audioWorklet.addModule(url).catch(() => {}), // already added on an earlier open
      ])
      URL.revokeObjectURL(url)
      if (socket.current !== ws) { // closed meanwhile
        stream.getTracks().forEach(t => t.stop())
        return
      }
      mic.current = stream

      const source = ctx.createMediaStreamSource(stream)
      const capture = new AudioWorkletNode(ctx, 'capture')
      // A worklet only runs while connected to the output; this one is silent.
      const sink = ctx.createGain()
      sink.gain.value = 0
      source.connect(capture).connect(sink).connect(ctx.destination)
      nodes.current = [source, capture, sink]
      capture.port.onmessage = e => {
        if (!ctx || ctx.currentTime < playEnd.current + ECHO_TAIL_S) return // muted while replying
        if (ready && ws.readyState === WebSocket.OPEN) ws.send(e.data)
        else if (pending.length < MAX_PENDING) pending.push(e.data)
      }
      setStep(s => (s === 'connecting' ? 'listening' : s))
      closeAfter(NO_SPEECH_MS)
    } catch (e) {
      hangUp()
      setError(window.isSecureContext ? `Microphone unavailable: ${e}` : 'The microphone needs HTTPS.')
      setStep('error')
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [hangUp, closeAfter])

  useEffect(() => {
    start()
    return () => {
      hangUp()
      ctx?.close().catch(() => {})
      ctx = null
    }
  }, [start, hangUp])

  function retry() {
    primeAssistantAudio()
    start()
  }

  const status = {
    connecting: 'Connecting…',
    listening: 'Listening… say what to add, change or remove.',
    hearing: 'Listening…',
    replying: '',
    error: '',
  }[step]

  return (
    <Modal
      title="Assistant"
      onClose={onClose}
      footer={step === 'error' ? <button className="btn-primary" onClick={retry}>Try again</button> : undefined}
    >
      <div style={{ minHeight: 120, display: 'flex', flexDirection: 'column', gap: 10, justifyContent: 'center' }}>
        {lines.map((line, i) => (
          <p
            key={i}
            style={line.who === 'you' ? { fontSize: 13, color: 'var(--text-secondary)' } : { fontSize: 16 }}
          >
            {line.who === 'you' ? `“${line.text}”` : line.text}
          </p>
        ))}
        {actions.length > 0 && (
          <ul style={{ fontSize: 13, color: 'var(--text-secondary)', paddingLeft: 18 }}>
            {actions.map((a, i) => <li key={i}>{a}</li>)}
          </ul>
        )}
        {status && (
          <div style={{ display: 'flex', alignItems: 'center', gap: 10, color: 'var(--text-secondary)' }}>
            {(step === 'listening' || step === 'hearing') && <span className="assistant-rec-dot" />}
            <span>{status}</span>
          </div>
        )}
        {error && <p style={{ color: 'var(--accent-red)', fontSize: 14 }}>{error}</p>}
      </div>
    </Modal>
  )
}
