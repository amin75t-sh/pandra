import workletUrl from './pcm-capture.worklet.ts?worker&url'

export interface RecordedAudio {
  /** 16 kHz mono PCM for local tinyasr transcription. */
  pcm: Float32Array
  /** Compressed audio clip for playback & server persistence (null if unsupported). */
  audioBlob: Blob | null
  durationMs: number
  /** Normalized 0..100 amplitude bars for the Telegram-style waveform. */
  waveform: number[]
}

export interface RecordingSession {
  /** Stop, flush and return PCM + compressed audio + waveform summary. */
  stop(): Promise<RecordedAudio>
  /** Stop immediately and discard everything (mic track released). */
  cancel(): void
}

export interface StartRecordingOptions {
  /** ~20 Hz normalized RMS level for the live recording waveform. */
  onLevel?: (level: number) => void
}

type AudioContextCtor = new (options?: AudioContextOptions) => AudioContext

function audioContextCtor(): AudioContextCtor | undefined {
  const g = globalThis as unknown as {
    AudioContext?: AudioContextCtor
    webkitAudioContext?: AudioContextCtor
  }
  return g.AudioContext ?? g.webkitAudioContext
}

const MIME_CANDIDATES = [
  'audio/webm;codecs=opus',
  'audio/webm',
  'audio/mp4',
  'audio/ogg;codecs=opus',
] as const

function pickAudioMime(): string | undefined {
  if (typeof MediaRecorder === 'undefined' || typeof MediaRecorder.isTypeSupported !== 'function') {
    return undefined
  }
  return MIME_CANDIDATES.find((mime) => MediaRecorder.isTypeSupported(mime))
}

/** Downsample raw 0..1 RMS level ticks into `bars` integer heights in 10..100. */
export function sampleWaveform(levels: readonly number[], bars = 28): number[] {
  if (bars <= 0) return []
  if (levels.length === 0) return new Array<number>(bars).fill(20)
  const out: number[] = []
  for (let i = 0; i < bars; i++) {
    const start = Math.floor((i * levels.length) / bars)
    const end = Math.max(start + 1, Math.floor(((i + 1) * levels.length) / bars))
    let peak = 0
    for (let j = start; j < end && j < levels.length; j++) {
      if (levels[j] > peak) peak = levels[j]
    }
    const clamped = Math.max(0, Math.min(1, peak))
    out.push(Math.round(12 + clamped * 88))
  }
  return out
}

/**
 * Opens the microphone and pipes it through both the pcm-capture AudioWorklet
 * (16 kHz mono PCM for local ASR) and a low-bitrate MediaRecorder (compressed
 * clip for Telegram-style playback and persistence). Every exit path stops all
 * tracks and closes the AudioContext so the mic indicator never stays lit.
 */
export async function startRecording(
  options: StartRecordingOptions = {},
): Promise<RecordingSession> {
  const stream = await navigator.mediaDevices.getUserMedia({
    audio: {
      channelCount: 1,
      echoCancellation: true,
      noiseSuppression: true,
      autoGainControl: true,
    },
  })

  const Ctor = audioContextCtor()
  if (!Ctor) {
    stream.getTracks().forEach((t) => t.stop())
    throw new Error('AudioContext is not available')
  }

  let ctx: AudioContext
  try {
    ctx = new Ctor({ sampleRate: 16000 })
  } catch {
    ctx = new Ctor()
  }

  const startedAt = performance.now()
  let source: MediaStreamAudioSourceNode | null = null
  let node: AudioWorkletNode | null = null
  let gain: GainNode | null = null
  let mediaRecorder: MediaRecorder | null = null
  let closed = false
  let chunks: Float32Array[] = []
  let encodedChunks: Blob[] = []
  let levelSamples: number[] = []
  let recorderStoppedPromise: Promise<void> | null = null

  const stopMediaRecorder = (): Promise<void> => {
    if (!mediaRecorder) return Promise.resolve()
    if (recorderStoppedPromise) return recorderStoppedPromise
    const mr = mediaRecorder
    if (mr.state === 'inactive') return Promise.resolve()
    recorderStoppedPromise = new Promise<void>((resolve) => {
      const done = () => {
        window.clearTimeout(timer)
        resolve()
      }
      const timer = window.setTimeout(done, 400)
      mr.addEventListener('stop', done, { once: true })
      try {
        mr.stop()
      } catch {
        done()
      }
    })
    return recorderStoppedPromise
  }

  const cleanup = () => {
    if (closed) return
    closed = true
    if (mediaRecorder && mediaRecorder.state !== 'inactive') {
      try {
        mediaRecorder.stop()
      } catch {
        /* ignore */
      }
    }
    mediaRecorder = null
    if (node) {
      node.port.onmessage = null
      try {
        node.disconnect()
      } catch {
        /* already disconnected */
      }
    }
    try {
      source?.disconnect()
    } catch {
      /* already disconnected */
    }
    try {
      gain?.disconnect()
    } catch {
      /* already disconnected */
    }
    stream.getTracks().forEach((track) => track.stop())
    void ctx.close().catch(() => {})
    chunks = []
    encodedChunks = []
    levelSamples = []
  }

  try {
    await ctx.audioWorklet.addModule(workletUrl)
    source = ctx.createMediaStreamSource(stream)
    node = new AudioWorkletNode(ctx, 'pcm-capture', {
      numberOfInputs: 1,
      numberOfOutputs: 1,
      outputChannelCount: [1],
      channelCount: 1,
      channelCountMode: 'explicit',
    })
    // Gain 0 keeps the graph pulling audio without playing the mic back.
    gain = ctx.createGain()
    gain.gain.value = 0
    source.connect(node)
    node.connect(gain)
    gain.connect(ctx.destination)
    const worklet = node
    worklet.port.onmessage = (event: MessageEvent) => {
      const data = event.data as { type?: string; samples?: Float32Array; value?: number }
      if (data.type === 'pcm' && data.samples) chunks.push(data.samples)
      else if (data.type === 'level' && typeof data.value === 'number') {
        levelSamples.push(data.value)
        options.onLevel?.(data.value)
      }
    }
    void ctx.resume().catch(() => {})

    // Parallel compressed capture for playback + persistence; failure is non-fatal.
    const mime = pickAudioMime()
    if (typeof MediaRecorder !== 'undefined') {
      try {
        const mr = new MediaRecorder(
          stream,
          mime ? { mimeType: mime, audioBitsPerSecond: 24_000 } : { audioBitsPerSecond: 24_000 },
        )
        mr.ondataavailable = (ev) => {
          if (ev.data && ev.data.size > 0) encodedChunks.push(ev.data)
        }
        mr.start(250)
        mediaRecorder = mr
      } catch {
        mediaRecorder = null
      }
    }
  } catch (err) {
    cleanup()
    throw err
  }

  const activeNode = node

  return {
    async stop(): Promise<RecordedAudio> {
      if (closed) {
        return { pcm: new Float32Array(0), audioBlob: null, durationMs: 0, waveform: [] }
      }
      const durationMs = Math.max(0, Math.round(performance.now() - startedAt))
      await Promise.all([
        new Promise<void>((resolve) => {
          if (!activeNode) {
            resolve()
            return
          }
          let settled = false
          const finish = () => {
            if (settled) return
            settled = true
            window.clearTimeout(timer)
            activeNode.port.removeEventListener('message', onMessage)
            resolve()
          }
          const onMessage = (event: MessageEvent) => {
            if ((event.data as { type?: string })?.type === 'flushed') finish()
          }
          const timer = window.setTimeout(finish, 150)
          activeNode.port.addEventListener('message', onMessage)
          activeNode.port.postMessage({ type: 'flush' })
        }),
        stopMediaRecorder(),
      ])
      // Snapshot buffers before cleanup() clears them.
      const total = chunks.reduce((sum, chunk) => sum + chunk.length, 0)
      const pcm = new Float32Array(total)
      let offset = 0
      for (const chunk of chunks) {
        pcm.set(chunk, offset)
        offset += chunk.length
      }
      const blobType = mediaRecorder?.mimeType || encodedChunks[0]?.type || 'audio/webm'
      const audioBlob =
        encodedChunks.length > 0 ? new Blob(encodedChunks, { type: blobType }) : null
      const waveform = sampleWaveform(levelSamples)
      cleanup()
      return { pcm, audioBlob, durationMs, waveform }
    },

    cancel(): void {
      cleanup()
    },
  }
}
