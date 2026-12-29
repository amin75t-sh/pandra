import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, existsSync } from 'node:fs'

import {
  CANCEL_THRESHOLD_PX,
  LOCK_THRESHOLD_PX,
  MAX_RECORDING_MS,
  TAP_MAX_MS,
  classifyDrag,
  formatRecordingTime,
  initialVoiceState,
  isShortTap,
  voiceReducer,
} from '../src/shared/voice/voiceState'
import { cleanTranscript, pickLanguage } from '../src/shared/voice/lid'
import { routeTranscript } from '../src/shared/voice/transcript'
import {
  BASE_VOICE_KEYS,
  CACHE_NAME,
  EN_VOICE_KEY,
  createAsrAssets,
} from '../src/shared/voice/asrAssets'
import { supportsVoiceInput } from '../src/shared/voice/capabilities'

// ---------------------------------------------------------------------------
// Gesture / state machine
// ---------------------------------------------------------------------------

test('a short tap cancels instead of transcribing', () => {
  let state = voiceReducer(initialVoiceState, { type: 'press' })
  assert.equal(state.phase, 'recording')
  assert.equal(isShortTap(TAP_MAX_MS - 1), true)
  assert.equal(isShortTap(TAP_MAX_MS), false)
  state = voiceReducer(state, { type: 'release', elapsedMs: 300 })
  assert.equal(state.phase, 'idle')
})

test('releasing a held press starts transcription', () => {
  let state = voiceReducer(initialVoiceState, { type: 'press' })
  state = voiceReducer(state, { type: 'release', elapsedMs: 900 })
  assert.equal(state.phase, 'transcribing')
  state = voiceReducer(state, { type: 'transcribe-done' })
  assert.equal(state.phase, 'idle')
})

test('dragging toward inline-start (right in RTL) cancels the recording', () => {
  const drag = classifyDrag(CANCEL_THRESHOLD_PX, 0)
  assert.equal(drag.cancelArmed, true)
  assert.equal(drag.lockArmed, false)
  assert.equal(classifyDrag(CANCEL_THRESHOLD_PX - 1, 0).cancelArmed, false)

  let state = voiceReducer(initialVoiceState, { type: 'press' })
  state = voiceReducer(state, { type: 'drag', dx: CANCEL_THRESHOLD_PX, dy: 0 })
  assert.equal(state.phase, 'idle')
  assert.equal(state.cancelArmed, false)
})

test('dragging upward locks the recording', () => {
  const drag = classifyDrag(0, -LOCK_THRESHOLD_PX)
  assert.equal(drag.lockArmed, true)
  assert.equal(classifyDrag(0, -(LOCK_THRESHOLD_PX - 1)).lockArmed, false)

  let state = voiceReducer(initialVoiceState, { type: 'press' })
  state = voiceReducer(state, { type: 'drag', dx: 0, dy: -LOCK_THRESHOLD_PX })
  assert.equal(state.phase, 'locked')
  assert.equal(state.lockArmed, true)
  // Releasing the finger once locked keeps recording until send/cancel.
  state = voiceReducer(state, { type: 'release', elapsedMs: 2000 })
  assert.equal(state.phase, 'locked')
})

test('locked recording sends to transcribing and cancels to idle', () => {
  let state = voiceReducer(initialVoiceState, { type: 'press' })
  state = voiceReducer(state, { type: 'drag', dx: 0, dy: -LOCK_THRESHOLD_PX })
  const sent = voiceReducer(state, { type: 'send' })
  assert.equal(sent.phase, 'transcribing')
  const cancelled = voiceReducer(state, { type: 'cancel' })
  assert.equal(cancelled.phase, 'idle')
  assert.equal(cancelled.lockArmed, false)
})

test('the 60 second cap stops recording and starts transcription', () => {
  assert.equal(MAX_RECORDING_MS, 60_000)
  let state = voiceReducer(initialVoiceState, { type: 'press' })
  state = voiceReducer(state, { type: 'tick', elapsedMs: MAX_RECORDING_MS - 1 })
  assert.equal(state.phase, 'recording')
  state = voiceReducer(state, { type: 'tick', elapsedMs: MAX_RECORDING_MS })
  assert.equal(state.phase, 'transcribing')
})

test('download phases return to idle on completion or failure', () => {
  let state = voiceReducer(initialVoiceState, { type: 'download-start' })
  assert.equal(state.phase, 'downloading')
  state = voiceReducer(state, { type: 'download-done' })
  assert.equal(state.phase, 'idle')

  state = voiceReducer(initialVoiceState, { type: 'download-start' })
  state = voiceReducer(state, { type: 'download-error' })
  assert.equal(state.phase, 'idle')
})

test('recording timer formats as m:ss', () => {
  assert.equal(formatRecordingTime(0), '0:00')
  assert.equal(formatRecordingTime(7000), '0:07')
  assert.equal(formatRecordingTime(65_000), '1:05')
  assert.equal(formatRecordingTime(-500), '0:00')
})

// ---------------------------------------------------------------------------
// Language ID + transcript cleanup
// ---------------------------------------------------------------------------

test('tinylid picks English only when English is confident and ahead of Persian', () => {
  assert.equal(pickLanguage(['fa', 'en', 'ar'], [0.85, 0.05, 0.1]), 'fa')
  assert.equal(pickLanguage(['fa', 'en', 'ar'], [0.1, 0.85, 0.05]), 'en')
})

test('ambiguous or low confidence language ID falls back to Persian', () => {
  assert.equal(pickLanguage(['fa', 'en'], [0.45, 0.45]), 'fa')
  assert.equal(pickLanguage(['fa', 'en'], [0.4, 0.5]), 'fa')
  assert.equal(pickLanguage(['fa', 'en'], [0.02, 0.03]), 'fa')
  assert.equal(pickLanguage(['fa'], [1]), 'fa')
  assert.equal(pickLanguage(['en'], [1]), 'en')
})

test('transcript cleanup trims and collapses whitespace', () => {
  assert.equal(cleanTranscript('  سلام   دنیا \n  چطوری  '), 'سلام دنیا چطوری')
  assert.equal(cleanTranscript('   \n  '), '')
  assert.equal(cleanTranscript('hello   world'), 'hello world')
})

// ---------------------------------------------------------------------------
// Output routing
// ---------------------------------------------------------------------------

test('online transcript without an image is sent as a message', () => {
  assert.deepEqual(
    routeTranscript({ text: '  سلام  ', online: true, hasImage: false }),
    { kind: 'send', text: 'سلام' },
  )
})

test('online transcript with a pending image sends the image message', () => {
  assert.deepEqual(
    routeTranscript({ text: 'این شکل رو توضیح بده', online: true, hasImage: true }),
    { kind: 'send-image', text: 'این شکل رو توضیح بده' },
  )
})

test('offline transcript is kept as a draft', () => {
  assert.deepEqual(
    routeTranscript({ text: 'معادله درجه دو', online: false, hasImage: false }),
    { kind: 'draft', text: 'معادله درجه دو' },
  )
})

test('empty or silent transcript is not sent anywhere', () => {
  assert.deepEqual(
    routeTranscript({ text: '   ', online: true, hasImage: false }),
    { kind: 'empty', text: '' },
  )
})

// ---------------------------------------------------------------------------
// Asset caching + download progress
// ---------------------------------------------------------------------------

const MANIFEST = {
  version: 'test-v1',
  files: {
    wasm: { file: 'tinyasr.wasm', bytes: 4, sha256: '' },
    vad: { file: 'silero_vad.onnx.gz', bytes: 3, sha256: '' },
    tinylid: { file: 'tinylid.bin.gz', bytes: 2, sha256: '' },
    fa: { file: 'fa.tzf.gz', bytes: 5, sha256: '' },
    en: { file: 'en-fa.tzf.gz', bytes: 6, sha256: '' },
  },
} as const

const FILE_BYTES: Record<string, Uint8Array> = {
  '/asr/tinyasr.wasm': new Uint8Array([1, 2, 3, 4]),
  '/asr/silero_vad.onnx.gz': new Uint8Array([2, 3, 4]),
  '/asr/tinylid.bin.gz': new Uint8Array([3, 4]),
  '/asr/fa.tzf.gz': new Uint8Array([4, 5, 6, 7, 8]),
  '/asr/en-fa.tzf.gz': new Uint8Array([5, 6, 7, 8, 9, 10]),
}

function memoryCacheStorage() {
  const stores = new Map<string, Map<string, Response>>()
  return {
    stores,
    async open(name: string) {
      if (!stores.has(name)) stores.set(name, new Map())
      const store = stores.get(name)!
      return {
        async match(req: string | Request) {
          const key = typeof req === 'string' ? req : req.url
          return store.get(key)?.clone()
        },
        async put(req: string | Request, res: Response) {
          const key = typeof req === 'string' ? req : req.url
          store.set(key, res.clone())
        },
      }
    },
  }
}

function memoryFetch(log: string[], override?: (url: string, init?: RequestInit) => Promise<Response> | null) {
  return async (input: string | URL | Request, init?: RequestInit): Promise<Response> => {
    const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url
    log.push(url)
    const custom = override?.(url, init)
    if (custom) return custom
    if (url === '/asr/manifest.json') {
      return new Response(JSON.stringify(MANIFEST), {
        status: 200,
        headers: { 'content-type': 'application/json' },
      })
    }
    const bytes = FILE_BYTES[url]
    if (!bytes) return new Response('not found', { status: 404 })
    const mid = Math.max(1, Math.floor(bytes.length / 2))
    const stream = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(bytes.slice(0, mid))
        controller.enqueue(bytes.slice(mid))
        controller.close()
      },
    })
    return new Response(stream, {
      status: 200,
      headers: { 'content-length': String(bytes.length) },
    })
  }
}

test('base assets download with monotonic progress and land in cache', async () => {
  const cacheStorage = memoryCacheStorage()
  const log: string[] = []
  const progress: number[] = []
  const assets = createAsrAssets({
    fetch: memoryFetch(log),
    caches: cacheStorage as never,
    baseUrl: '/asr',
  })

  const buffers = await assets.ensure([...BASE_VOICE_KEYS], {
    onProgress: (p) => progress.push(p.overall),
  })

  assert.deepEqual([...buffers.keys()].sort(), [...BASE_VOICE_KEYS].sort())
  assert.deepEqual(progress, [...progress].sort((a, b) => a - b))
  assert.equal(progress[progress.length - 1], 100)
  assert.deepEqual([...new Uint8Array(buffers.get('fa')!)], [...FILE_BYTES['/asr/fa.tzf.gz']])
  assert.ok(cacheStorage.stores.has(CACHE_NAME))
  const cached = cacheStorage.stores.get(CACHE_NAME)!
  for (const key of BASE_VOICE_KEYS) {
    const url = `/asr/${MANIFEST.files[key].file}`
    assert.ok(cached.has(url), `${url} should be cached`)
    assert.ok(log.includes(url), `${url} should be fetched`)
  }
  assert.ok(!log.includes('/asr/en-fa.tzf.gz'), 'en model must stay on-demand')
})

test('cached base assets are reused without refetching files', async () => {
  const cacheStorage = memoryCacheStorage()
  const firstLog: string[] = []
  const first = createAsrAssets({ fetch: memoryFetch(firstLog), caches: cacheStorage as never, baseUrl: '/asr' })
  await first.ensure([...BASE_VOICE_KEYS])
  assert.equal(await first.isReady([...BASE_VOICE_KEYS]), true)
  assert.equal(await first.isReady([EN_VOICE_KEY]), false)

  const secondLog: string[] = []
  const second = createAsrAssets({ fetch: memoryFetch(secondLog), caches: cacheStorage as never, baseUrl: '/asr' })
  assert.equal(await second.isReady([...BASE_VOICE_KEYS]), true)
  const buffers = await second.ensure([...BASE_VOICE_KEYS])
  assert.deepEqual([...new Uint8Array(buffers.get('fa')!)], [...FILE_BYTES['/asr/fa.tzf.gz']])
  assert.deepEqual(secondLog, ['/asr/manifest.json'], 'only the manifest may be fetched again')
})

test('english model is fetched on demand without touching base assets', async () => {
  const cacheStorage = memoryCacheStorage()
  const log: string[] = []
  const assets = createAsrAssets({ fetch: memoryFetch(log), caches: cacheStorage as never, baseUrl: '/asr' })
  await assets.ensure([...BASE_VOICE_KEYS])
  log.length = 0

  const buffers = await assets.ensure([EN_VOICE_KEY])
  assert.deepEqual([...new Uint8Array(buffers.get(EN_VOICE_KEY)!)], [...FILE_BYTES['/asr/en-fa.tzf.gz']])
  assert.deepEqual(log, ['/asr/en-fa.tzf.gz'])
  assert.equal(await assets.isReady([EN_VOICE_KEY]), true)
})

test('cached assets still work offline when the manifest fetch fails', async () => {
  const cacheStorage = memoryCacheStorage()
  const online = createAsrAssets({
    fetch: memoryFetch([]),
    caches: cacheStorage as never,
    baseUrl: '/asr',
  })
  await online.ensure([...BASE_VOICE_KEYS])

  const offlineLog: string[] = []
  const offlineFetch = (async (input: string | URL | Request) => {
    const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url
    offlineLog.push(url)
    throw new TypeError('Failed to fetch')
  }) as typeof fetch
  const offline = createAsrAssets({
    fetch: offlineFetch,
    caches: cacheStorage as never,
    baseUrl: '/asr',
  })

  assert.equal(await offline.isReady([...BASE_VOICE_KEYS]), true)
  const buffers = await offline.ensure([...BASE_VOICE_KEYS])
  assert.deepEqual([...new Uint8Array(buffers.get('fa')!)], [...FILE_BYTES['/asr/fa.tzf.gz']])
  assert.ok(!offlineLog.includes('/asr/fa.tzf.gz'), 'no model file may be fetched offline')
})

test('aborting a download rejects with AbortError and caches nothing partial', async () => {
  const cacheStorage = memoryCacheStorage()
  const ac = new AbortController()
  const fetchImpl = memoryFetch([], (url) => {
    if (url === '/asr/fa.tzf.gz') {
      return new Promise<Response>((_, reject) => {
        ac.signal.addEventListener('abort', () => {
          reject(new DOMException('The operation was aborted.', 'AbortError'))
        })
      })
    }
    return null
  })
  const assets = createAsrAssets({ fetch: fetchImpl, caches: cacheStorage as never, baseUrl: '/asr' })
  const pending = assets.ensure([...BASE_VOICE_KEYS], { signal: ac.signal })
  setTimeout(() => ac.abort(), 20)
  await assert.rejects(pending, (err: unknown) => (err as Error).name === 'AbortError')
  assert.equal(await assets.isReady([...BASE_VOICE_KEYS]), false)
  const cached = cacheStorage.stores.get(CACHE_NAME)
  assert.ok(!cached?.has('/asr/fa.tzf.gz'))
})

// ---------------------------------------------------------------------------
// Browser capability detection
// ---------------------------------------------------------------------------

function capableEnv(overrides: Record<string, unknown> = {}) {
  return {
    navigator: { mediaDevices: { getUserMedia: async () => null } },
    AudioContext: function AudioContext() {},
    Worker: function Worker() {},
    caches: { open: async () => null },
    WebAssembly,
    ...overrides,
  }
}

test('capability check passes on a full modern browser environment', () => {
  assert.equal(supportsVoiceInput(capableEnv()), true)
})

test('capability check rejects missing microphone, worker, cache or SIMD', () => {
  assert.equal(supportsVoiceInput(capableEnv({ navigator: {} })), false)
  assert.equal(supportsVoiceInput(capableEnv({ Worker: undefined })), false)
  assert.equal(supportsVoiceInput(capableEnv({ caches: undefined })), false)
  assert.equal(supportsVoiceInput(capableEnv({ WebAssembly: { validate: () => false } })), false)
})

// ---------------------------------------------------------------------------
// Infra / wiring checks
// ---------------------------------------------------------------------------

const root = new URL('../', import.meta.url)
const read = (path: string) => readFileSync(new URL(path, root), 'utf8')

test('AppIcon knows the mic glyph', () => {
  const src = read('src/shared/icons/AppIcon.tsx')
  assert.match(src, /'mic'/)
})

test('nginx serves /asr with 404 fallback and distinct cache policy for manifest', () => {
  const conf = read('nginx.conf')
  assert.match(conf, /location = \/asr\/manifest\.json/)
  assert.match(conf, /location \^~ \/asr\//)
  assert.match(conf, /application\/wasm\s+wasm/)
  assert.match(conf, /try_files \$uri =404/)
  assert.match(conf, /immutable/)
  assert.match(conf, /no-cache/)
})

test('vite excludes /asr from the service worker shell fallback and serves it in dev', () => {
  const conf = read('vite.config.ts')
  assert.match(conf, /\/\^\\\/asr\\\/\//)
  assert.match(conf, /serveAsrAssets|asrAssets/)
})

test('asr assets are gitignored and mounted into both compose stacks', () => {
  const webRoot = new URL('../../', root)
  const gitignore = readFileSync(new URL('.gitignore', webRoot), 'utf8')
  assert.match(gitignore, /^deploy\/asr\/$/m)
  const prod = readFileSync(new URL('docker-compose.yml', webRoot), 'utf8')
  const dev = readFileSync(new URL('docker-compose.dev.yml', webRoot), 'utf8')
  assert.match(prod, /\.\/deploy\/asr:\/usr\/share\/nginx\/html\/asr:ro/)
  assert.match(dev, /\.\/deploy\/asr:\/app\/deploy-asr:ro/)
})

test('asset fetch script exists', () => {
  assert.equal(existsSync(new URL('scripts/fetch-asr-assets.mjs', root)), true)
})

test('android app declares RECORD_AUDIO and grants WebView audio capture same-origin', () => {
  const android = new URL('../../../app/pandra_bot/android/app/src/main/', root)
  const manifest = readFileSync(new URL('AndroidManifest.xml', android), 'utf8')
  assert.match(manifest, /android\.permission\.RECORD_AUDIO/)
  const activity = readFileSync(
    new URL('kotlin/ir/pandra/bot/twa/WebViewFallbackActivity.kt', android),
    'utf8',
  )
  assert.match(activity, /onPermissionRequest/)
  assert.match(activity, /RESOURCE_AUDIO_CAPTURE/)
  assert.match(activity, /TwaUrls\.sameOrigin/)
  assert.match(activity, /onRequestPermissionsResult/)
})

test('VoiceComposerBar hides transcribing state while TutorPage renders VoiceMessageBubble', () => {
  const bar = read('src/pages/Tutor/components/VoiceComposerBar.tsx')
  assert.match(bar, /voice\.phase === 'transcribing'\) return null/)
  const bubble = read('src/pages/Tutor/components/VoiceMessageBubble.tsx')
  assert.match(bubble, /نمایش متن ویس/)
  assert.match(bubble, /تلاش مجدد/)
  const page = read('src/pages/Tutor/TutorPage.tsx')
  assert.match(page, /<VoiceMessageBubble/)
  assert.match(page, /<StreamStatus phase=\{converting \? 'understanding'/)
  assert.match(read('src/pages/Tutor/useTurnVoice.ts'), /uploadTutorVoice/)
})
