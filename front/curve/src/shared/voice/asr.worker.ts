/**
 * tinyasr WebAssembly worker: runs spoken language ID through tinylid and
 * full-context transcription through tinyasr's file API, entirely on-device.
 *
 * Based on the reference demo in dkaraush/tinyasr (`web/index.html`):
 * one module instance carries both the C APIs, the host only moves bytes
 * and JSON-shaped messages across the worker port.
 */
import { cleanTranscript, pickLanguage, type VoiceLang } from './lid'

// Worker global scope without pulling the WebWorker lib into the app tsconfig.
const worker = globalThis as unknown as {
  postMessage: (message: unknown, transfer?: Transferable[]) => void
  onmessage: ((event: MessageEvent) => void) | null
}

interface WasmExports {
  memory: WebAssembly.Memory
  tinyasr_alloc(n: number): number
  tinyasr_dealloc(p: number, n: number): void
  tinyasr_load(
    asr: number,
    asrLen: number,
    vad: number,
    vadLen: number,
    err: number,
    errLen: number,
  ): number
  tinyasr_file_new(m: number, pcm: number, n: number, langs: number, beam: number): number
  tinyasr_file_next(f: number): number
  tinyasr_file_free(f: number): void
  tinylid_alloc(n: number): number
  tinylid_dealloc(p: number, n: number): void
  tinylid_load(p: number, len: number): number
  tinylid_num_languages(h: number): number
  tinylid_language(h: number, i: number): number
  tinylid_predict(
    h: number,
    audio: number,
    n: number,
    sampleRate: number,
    exact: number,
    out: number,
  ): number
}

let x: WasmExports | null = null
let vadBytes: Uint8Array | null = null
let lidHandle = 0
let lidLabels: string[] = []
const models = new Map<VoiceLang, number>()
const decoder = new TextDecoder()

function requireWasm(): WasmExports {
  if (!x) throw new Error('ASR worker is not initialized')
  return x
}

function str(ptr: number): string {
  if (!ptr) return ''
  const mem = new Uint8Array(requireWasm().memory.buffer)
  let end = ptr
  while (mem[end] !== 0) end++
  return decoder.decode(mem.slice(ptr, end))
}

function put(bytes: Uint8Array): [number, number] {
  const w = requireWasm()
  const ptr = w.tinyasr_alloc(Math.max(1, bytes.length))
  new Uint8Array(w.memory.buffer).set(bytes, ptr)
  return [ptr, bytes.length]
}

function free(pair: [number, number]): void {
  requireWasm().tinyasr_dealloc(pair[0], pair[1])
}

function cstr(text: string): [number, number] {
  return put(new TextEncoder().encode(`${text}\0`))
}

async function maybeGunzip(buffer: ArrayBuffer): Promise<Uint8Array> {
  const bytes = new Uint8Array(buffer)
  if (bytes.length < 2 || bytes[0] !== 0x1f || bytes[1] !== 0x8b) return bytes
  const stream = new Blob([bytes.slice()]).stream().pipeThrough(new DecompressionStream('gzip'))
  return new Uint8Array(await new Response(stream).arrayBuffer())
}

async function loadModelAsync(lang: VoiceLang, buffer: ArrayBuffer): Promise<void> {
  const w = requireWasm()
  if (!vadBytes) throw new Error('VAD bytes missing')
  if (models.has(lang)) return
  const modelBytes = await maybeGunzip(buffer)
  const a = put(modelBytes)
  const v = put(vadBytes)
  const err = w.tinyasr_alloc(256)
  try {
    const ptr = w.tinyasr_load(a[0], a[1], v[0], v[1], err, 256)
    if (!ptr) {
      throw new Error(str(err) || `could not load model ${lang}`)
    }
    models.set(lang, ptr)
  } finally {
    free(a)
    free(v)
    w.tinyasr_dealloc(err, 256)
  }
}

function predictLanguage(pcm: Float32Array): VoiceLang {
  const w = requireWasm()
  if (!lidHandle || lidLabels.length === 0) return 'fa'
  const n = pcm.length
  const audio = w.tinylid_alloc(n * 4)
  const out = w.tinylid_alloc(lidLabels.length * 4)
  try {
    new Float32Array(w.memory.buffer, audio, n).set(pcm)
    const rc = w.tinylid_predict(lidHandle, audio, n, 16000, 0, out)
    if (rc !== 0) return 'fa'
    const probs = new Float32Array(w.memory.buffer, out, lidLabels.length).slice()
    return pickLanguage(lidLabels, probs)
  } finally {
    w.tinylid_dealloc(audio, n * 4)
    w.tinylid_dealloc(out, lidLabels.length * 4)
  }
}

function joinWords(words: string[]): string {
  let out = ''
  for (const word of words) {
    if (!word) continue
    if (!out || /^[.,!?،؛:;)\]»]/.test(word)) out += word
    else out += ` ${word}`
  }
  return out
}

function decode(lang: VoiceLang, pcm: Float32Array): string {
  const w = requireWasm()
  const model = models.get(lang)
  if (!model) throw new Error(`model ${lang} is not loaded`)
  const n = pcm.length
  const pcmPtr = w.tinyasr_alloc(n * 4)
  const langs = cstr(lang)
  try {
    new Float32Array(w.memory.buffer, pcmPtr, n).set(pcm)
    // beam 4: the full-context pass's accurate default.
    const file = w.tinyasr_file_new(model, pcmPtr, n, langs[0], 4)
    if (!file) throw new Error('tinyasr_file_new failed')
    const words: string[] = []
    try {
      for (let r = w.tinyasr_file_next(file); r; r = w.tinyasr_file_next(file)) {
        const chunk = JSON.parse(str(r)) as Array<{ text?: string }>
        for (const item of chunk) if (item.text) words.push(item.text)
      }
    } finally {
      w.tinyasr_file_free(file)
    }
    return cleanTranscript(joinWords(words))
  } finally {
    free(langs)
    w.tinyasr_dealloc(pcmPtr, n * 4)
  }
}

// Waiting for the host to download and hand over the English model.
let awaitingModel: { lang: VoiceLang; resolve: (ok: boolean) => void } | null = null

function waitForModel(lang: VoiceLang): Promise<boolean> {
  return new Promise((resolve) => {
    awaitingModel = { lang, resolve }
  })
}

async function handleInit(msg: {
  wasm: ArrayBuffer
  vad: ArrayBuffer
  tinylid: ArrayBuffer
  fa: ArrayBuffer
}) {
  const wasmBytes = await maybeGunzip(msg.wasm)
  const instance = new WebAssembly.Instance(new WebAssembly.Module(wasmBytes as BufferSource), {
    env: { now: () => performance.now() / 1000 },
  })
  x = instance.exports as unknown as WasmExports
  vadBytes = await maybeGunzip(msg.vad)
  const lidBytes = await maybeGunzip(msg.tinylid)

  const w = requireWasm()
  const lidPtr = w.tinylid_alloc(lidBytes.length)
  try {
    new Uint8Array(w.memory.buffer).set(lidBytes, lidPtr)
    lidHandle = w.tinylid_load(lidPtr, lidBytes.length)
  } finally {
    w.tinylid_dealloc(lidPtr, lidBytes.length)
  }
  if (!lidHandle) throw new Error('could not load tinylid')
  const count = w.tinylid_num_languages(lidHandle)
  lidLabels = []
  for (let i = 0; i < count; i++) lidLabels.push(str(w.tinylid_language(lidHandle, i)))

  await loadModelAsync('fa', msg.fa)
}

async function handleTranscribe(id: number, pcmBuffer: ArrayBuffer) {
  const pcm = new Float32Array(pcmBuffer)
  let lang: VoiceLang = 'fa'
  if (pcm.length >= 1600) {
    try {
      lang = predictLanguage(pcm)
    } catch {
      lang = 'fa'
    }
  }
  if (lang === 'en' && !models.has('en')) {
    worker.postMessage({ type: 'need-model', id, lang: 'en' })
    const ok = await waitForModel('en')
    if (!ok || !models.has('en')) {
      if (models.has('fa')) lang = 'fa'
      else throw new Error('English model is not available')
    }
  }
  if (!models.has(lang)) throw new Error(`model ${lang} is not loaded`)
  const text = decode(lang, pcm)
  worker.postMessage({ type: 'result', id, text, lang })
}

worker.onmessage = (event: MessageEvent) => {
  const msg = event.data as Record<string, unknown>
  const type = msg?.type
  void (async () => {
    try {
      if (type === 'init') {
        await handleInit(msg as never)
        worker.postMessage({ type: 'ready' })
      } else if (type === 'model') {
        await loadModelAsync(msg.lang as VoiceLang, msg.buffer as ArrayBuffer)
        const waiting = awaitingModel
        awaitingModel = null
        waiting?.resolve(true)
      } else if (type === 'model-failed') {
        const waiting = awaitingModel
        awaitingModel = null
        waiting?.resolve(false)
      } else if (type === 'transcribe') {
        await handleTranscribe(msg.id as number, msg.pcm as ArrayBuffer)
      }
    } catch (err) {
      if (type === 'model' && awaitingModel) {
        const waiting = awaitingModel
        awaitingModel = null
        waiting.resolve(false)
      }
      worker.postMessage({
        type: 'error',
        id: msg?.id,
        message: String((err as Error)?.message ?? err),
      })
    }
  })()
}
