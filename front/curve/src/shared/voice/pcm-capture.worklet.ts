/**
 * AudioWorklet that turns the microphone stream into 16 kHz mono PCM chunks
 * and ~20 Hz RMS levels for the recording waveform. Runs off the main thread
 * so no WASM work happens while the student is still holding the button.
 */

declare const sampleRate: number
declare function registerProcessor(name: string, ctor: unknown): void
declare class AudioWorkletProcessor {
  readonly port: MessagePort
  constructor()
}

const TARGET_RATE = 16000
const LEVEL_INTERVAL_S = 0.05
const CHUNK_SAMPLES = 1024

class PcmCaptureProcessor extends AudioWorkletProcessor {
  private pos = 0
  private last = 0
  private levelSum = 0
  private levelCount = 0
  private levelTime = 0
  private buf = new Float32Array(CHUNK_SAMPLES)
  private bufLen = 0

  constructor() {
    super()
    this.port.onmessage = (event: MessageEvent) => {
      if (event.data?.type === 'flush') {
        this.emitChunk()
        this.port.postMessage({ type: 'flushed' })
      }
    }
  }

  private emitChunk() {
    if (this.bufLen === 0) return
    const samples = this.buf.slice(0, this.bufLen)
    this.bufLen = 0
    this.port.postMessage({ type: 'pcm', samples }, [samples.buffer])
  }

  private addSample(value: number) {
    this.buf[this.bufLen++] = value
    if (this.bufLen >= CHUNK_SAMPLES) this.emitChunk()
  }

  process(inputs: Float32Array[][], _outputs: Float32Array[][]): boolean {
    const input = inputs[0]?.[0]
    if (!input || input.length === 0) return true

    let sum = 0
    for (let i = 0; i < input.length; i++) sum += input[i] * input[i]
    this.levelSum += sum
    this.levelCount += input.length
    this.levelTime += input.length / sampleRate
    if (this.levelTime >= LEVEL_INTERVAL_S) {
      const rms = Math.sqrt(this.levelSum / Math.max(1, this.levelCount))
      this.port.postMessage({ type: 'level', value: Math.min(1, rms * 4) })
      this.levelSum = 0
      this.levelCount = 0
      this.levelTime = 0
    }

    if (Math.abs(sampleRate - TARGET_RATE) < 1) {
      for (let i = 0; i < input.length; i++) this.addSample(input[i])
      return true
    }

    // Linear-interpolation downsampler (e.g. 48 kHz device → 16 kHz).
    const ratio = sampleRate / TARGET_RATE
    const previous = this.last
    let pos = this.pos
    while (pos < input.length - 1) {
      const i = Math.floor(pos)
      const frac = pos - i
      const a = i < 0 ? previous : input[i]
      const b = input[i + 1]
      this.addSample(a + (b - a) * frac)
      pos += ratio
    }
    this.pos = pos - input.length
    this.last = input[input.length - 1]
    return true
  }
}

registerProcessor('pcm-capture', PcmCaptureProcessor)
