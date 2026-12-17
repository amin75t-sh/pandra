import workletUrl from './pcm-capture.worklet.ts?worker&url'

export interface RecordingSession {
  /** Stop, flush and return the recorded 16 kHz mono PCM. */
  stop(): Promise<Float32Array>
  /** Stop immediately and discard everything (mic track released). */
  cancel(): void
}

export interface StartRecordingOptions {
  /** ~20 Hz normalized RMS level for the waveform animation. */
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

/**
 * Opens the microphone and pipes it through the pcm-capture AudioWorklet.
 * Every exit path stops all tracks and closes the AudioContext so the
 * system microphone indicator never stays lit.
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

  let source: MediaStreamAudioSourceNode | null = null
  let node: AudioWorkletNode | null = null
  let gain: GainNode | null = null
  let closed = false
  let chunks: Float32Array[] = []

  const cleanup = () => {
    if (closed) return
    closed = true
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
      else if (data.type === 'level' && typeof data.value === 'number') options.onLevel?.(data.value)
    }
    void ctx.resume().catch(() => {})
  } catch (err) {
    cleanup()
    throw err
  }

  const activeNode = node

  return {
    async stop(): Promise<Float32Array> {
      if (closed) return new Float32Array(0)
      await new Promise<void>((resolve) => {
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
      })
      // Read chunks before cleanup() clears them.
      const total = chunks.reduce((sum, chunk) => sum + chunk.length, 0)
      const pcm = new Float32Array(total)
      let offset = 0
      for (const chunk of chunks) {
        pcm.set(chunk, offset)
        offset += chunk.length
      }
      cleanup()
      return pcm
    },

    cancel(): void {
      cleanup()
    },
  }
}
