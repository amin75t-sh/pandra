import type { VoiceLang } from './lid'

export interface AsrBaseBuffers {
  wasm: ArrayBuffer
  vad: ArrayBuffer
  tinylid: ArrayBuffer
  fa: ArrayBuffer
}

export interface AsrClientOptions {
  /** Base set: wasm + Silero VAD + tinylid + Persian model. */
  loadBase: () => Promise<AsrBaseBuffers>
  /** English model on demand (and Persian if the worker asks again). */
  loadLang: (lang: VoiceLang) => Promise<ArrayBuffer>
}

export interface AsrResult {
  text: string
  lang: VoiceLang
}

export interface AsrClient {
  transcribe(pcm: Float32Array): Promise<AsrResult>
  dispose(): void
}

/**
 * Owns the tinyasr Web Worker and its message protocol. The worker lives
 * until `dispose()`/`terminate()` — the hook keeps it around for a few
 * minutes of idle time and then frees the ~50 MB WASM heap.
 */
export function createAsrClient(options: AsrClientOptions): AsrClient {
  let worker: Worker | null = null
  let initPromise: Promise<void> | null = null
  let ready: { resolve: () => void; reject: (err: Error) => void } | null = null
  let nextId = 1
  const pending = new Map<number, { resolve: (r: AsrResult) => void; reject: (err: Error) => void }>()

  function failAll(err: Error) {
    ready?.reject(err)
    ready = null
    for (const p of pending.values()) p.reject(err)
    pending.clear()
  }

  function onMessage(event: MessageEvent) {
    const msg = event.data as {
      type?: string
      id?: number
      text?: string
      lang?: VoiceLang
      message?: string
    }
    if (!msg || typeof msg !== 'object') return
    if (msg.type === 'ready') {
      ready?.resolve()
      ready = null
      return
    }
    if (msg.type === 'need-model') {
      const lang = msg.lang ?? 'en'
      void options
        .loadLang(lang)
        .then((buffer) => {
          worker?.postMessage({ type: 'model', lang, buffer }, [buffer])
        })
        .catch(() => {
          worker?.postMessage({ type: 'model-failed', lang })
        })
      return
    }
    if (msg.type === 'result' && typeof msg.id === 'number') {
      const entry = pending.get(msg.id)
      pending.delete(msg.id)
      entry?.resolve({ text: msg.text ?? '', lang: msg.lang ?? 'fa' })
      return
    }
    if (msg.type === 'error') {
      const err = new Error(msg.message || 'ASR worker error')
      if (typeof msg.id === 'number') {
        const entry = pending.get(msg.id)
        pending.delete(msg.id)
        entry?.reject(err)
      } else {
        failAll(err)
      }
    }
  }

  function ensureWorker(): Promise<void> {
    if (initPromise) return initPromise
    initPromise = (async () => {
      const w = new Worker(new URL('./asr.worker.ts', import.meta.url), { type: 'module' })
      worker = w
      w.onmessage = onMessage
      w.onerror = (event) => {
        event.preventDefault?.()
        failAll(new Error(event.message || 'ASR worker crashed'))
      }
      w.onmessageerror = () => failAll(new Error('ASR worker message error'))
      try {
        const base = await options.loadBase()
        await new Promise<void>((resolve, reject) => {
          ready = { resolve, reject }
          w.postMessage(
            {
              type: 'init',
              wasm: base.wasm,
              vad: base.vad,
              tinylid: base.tinylid,
              fa: base.fa,
            },
            [base.wasm, base.vad, base.tinylid, base.fa],
          )
        })
      } catch (err) {
        w.terminate()
        worker = null
        initPromise = null
        throw err
      }
    })()
    return initPromise
  }

  return {
    async transcribe(pcm: Float32Array): Promise<AsrResult> {
      await ensureWorker()
      const w = worker
      if (!w) throw new Error('ASR worker unavailable')
      const id = nextId++
      const buffer =
        pcm.byteOffset === 0 && pcm.byteLength === pcm.buffer.byteLength
          ? (pcm.buffer as ArrayBuffer)
          : pcm.slice().buffer
      return new Promise<AsrResult>((resolve, reject) => {
        pending.set(id, { resolve, reject })
        w.postMessage({ type: 'transcribe', id, pcm: buffer }, [buffer])
      })
    },

    dispose(): void {
      worker?.terminate()
      worker = null
      initPromise = null
      ready = null
      pending.clear()
    },
  }
}
