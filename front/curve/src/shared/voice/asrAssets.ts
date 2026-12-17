/**
 * Downloads, caches and reports progress for the tinyasr browser assets.
 *
 * The model files are ~35 MB each, so they are never precached by the PWA:
 * the first touch of the mic fetches the base set (wasm + Silero VAD +
 * tinylid + Persian model) into Cache Storage with a byte-accurate progress
 * bar, and the English model is fetched only when tinylid first hears
 * English. Every later visit is served from Cache Storage, which is what
 * makes offline voice input work.
 */

export const CACHE_NAME = 'hamdars-tinyasr-v1'
export const BASE_VOICE_KEYS = ['wasm', 'vad', 'tinylid', 'fa'] as const
export const EN_VOICE_KEY = 'en'

export interface AsrAssetEntry {
  /** Filename under the base URL. `.gz` files are decompressed in the worker. */
  file: string
  bytes: number
  sha256: string
}

export interface AsrManifest {
  version: string
  files: Record<string, AsrAssetEntry>
}

export interface CacheLike {
  match(request: string | Request): Promise<Response | undefined>
  put(request: string | Request, response: Response): Promise<void>
}

export interface CacheStorageLike {
  open(name: string): Promise<CacheLike>
}

export interface AsrAssetsDeps {
  fetch: typeof fetch
  caches: CacheStorageLike
  baseUrl?: string
  cacheName?: string
}

export interface EnsureProgress {
  key: string
  downloaded: number
  total: number
  /** 0..100 aggregated over every key requested in this `ensure` call. */
  overall: number
}

export interface EnsureOptions {
  onProgress?: (progress: EnsureProgress) => void
  signal?: AbortSignal
}

export interface AsrAssets {
  manifest(): Promise<AsrManifest>
  isReady(keys: readonly string[]): Promise<boolean>
  ensure(keys: readonly string[], options?: EnsureOptions): Promise<Map<string, ArrayBuffer>>
}

function abortError(): Error {
  return new DOMException('The operation was aborted.', 'AbortError')
}

function defaultBaseUrl(): string {
  const env = (import.meta as ImportMeta & { env?: Record<string, string | undefined> }).env
  const configured = env?.VITE_ASR_BASE_URL?.trim()
  return (configured || '/asr').replace(/\/+$/, '')
}

export function createAsrAssets(deps: AsrAssetsDeps): AsrAssets {
  const baseUrl = (deps.baseUrl ?? defaultBaseUrl()).replace(/\/+$/, '')
  const cacheName = deps.cacheName ?? CACHE_NAME
  let manifestPromise: Promise<AsrManifest> | null = null

  function manifest(): Promise<AsrManifest> {
    if (!manifestPromise) {
      manifestPromise = (async () => {
        const url = `${baseUrl}/manifest.json`
        try {
          const res = await deps.fetch(url, { cache: 'no-store' })
          if (!res.ok) throw new Error(`asr manifest: ${res.status}`)
          const json = (await res.json()) as AsrManifest
          if (!json?.files) throw new Error('asr manifest is malformed')
          // Keep a copy with the assets so flagging offline after the first
          // download still knows the filenames and sizes.
          try {
            const cache = await deps.caches.open(cacheName)
            await cache.put(
              url,
              new Response(JSON.stringify(json), {
                status: 200,
                headers: { 'content-type': 'application/json' },
              }),
            )
          } catch {
            /* manifest caching is best-effort */
          }
          return json
        } catch (err) {
          try {
            const cache = await deps.caches.open(cacheName)
            const hit = await cache.match(url)
            if (hit) return (await hit.json()) as AsrManifest
          } catch {
            /* fall through to the original error */
          }
          throw err
        }
      })()
      // A failed fetch shouldn't poison the instance forever.
      manifestPromise.catch(() => {
        manifestPromise = null
      })
    }
    return manifestPromise
  }

  async function isReady(keys: readonly string[]): Promise<boolean> {
    try {
      const files = (await manifest()).files
      const cache = await deps.caches.open(cacheName)
      for (const key of keys) {
        const entry = files[key]
        if (!entry) return false
        const hit = await cache.match(`${baseUrl}/${entry.file}`)
        if (!hit) return false
      }
      return true
    } catch {
      return false
    }
  }

  async function download(
    key: string,
    entry: AsrAssetEntry,
    signal: AbortSignal | undefined,
    onBytes: (downloaded: number, total: number) => void,
  ): Promise<ArrayBuffer> {
    if (signal?.aborted) throw abortError()
    const url = `${baseUrl}/${entry.file}`
    const res = await deps.fetch(url, { signal })
    if (!res.ok) throw new Error(`asr asset ${key}: ${res.status}`)
    const headerLength = Number(res.headers.get('content-length') ?? 0)
    const total = entry.bytes || headerLength || 0

    let bytes: Uint8Array
    if (res.body) {
      const reader = res.body.getReader()
      const chunks: Uint8Array[] = []
      let downloaded = 0
      for (;;) {
        if (signal?.aborted) {
          await reader.cancel().catch(() => {})
          throw abortError()
        }
        const { done, value } = await reader.read()
        if (done) break
        if (value) {
          chunks.push(value)
          downloaded += value.byteLength
          onBytes(downloaded, total || downloaded)
        }
      }
      bytes = new Uint8Array(downloaded)
      let offset = 0
      for (const chunk of chunks) {
        bytes.set(chunk, offset)
        offset += chunk.byteLength
      }
    } else {
      bytes = new Uint8Array(await res.arrayBuffer())
      onBytes(bytes.byteLength, total || bytes.byteLength)
    }
    if (signal?.aborted) throw abortError()

    const cache = await deps.caches.open(cacheName)
    await cache.put(
      url,
      new Response(bytes.slice(), {
        status: 200,
        headers: { 'content-type': 'application/octet-stream' },
      }),
    )
    return bytes.buffer as ArrayBuffer
  }

  async function ensure(
    keys: readonly string[],
    options: EnsureOptions = {},
  ): Promise<Map<string, ArrayBuffer>> {
    const { onProgress, signal } = options
    const files = (await manifest()).files
    const cache = await deps.caches.open(cacheName)
    const totalAll = keys.reduce((sum, key) => sum + (files[key]?.bytes ?? 0), 0)

    const result = new Map<string, ArrayBuffer>()
    let completedBytes = 0

    const report = (key: string, downloaded: number, total: number) => {
      const inFlight = Math.min(downloaded, total || downloaded)
      const overall =
        totalAll > 0
          ? Math.min(100, Math.round(((completedBytes + inFlight) / totalAll) * 100))
          : 100
      onProgress?.({ key, downloaded, total, overall })
    }

    for (const key of keys) {
      if (signal?.aborted) throw abortError()
      const entry = files[key]
      if (!entry) throw new Error(`asr asset ${key} is not in the manifest`)
      const url = `${baseUrl}/${entry.file}`
      const expectedBytes = entry.bytes || 0

      const hit = await cache.match(url)
      if (hit) {
        const buffer = await hit.arrayBuffer()
        result.set(key, buffer)
        const size = expectedBytes || buffer.byteLength
        report(key, size, size)
        completedBytes += size
        continue
      }

      const buffer = await download(key, entry, signal, (downloaded, total) => {
        report(key, downloaded, total)
      })
      result.set(key, buffer)
      const size = expectedBytes || buffer.byteLength
      report(key, size, size)
      completedBytes += size
    }

    onProgress?.({
      key: keys[keys.length - 1] ?? '',
      downloaded: totalAll,
      total: totalAll,
      overall: 100,
    })
    return result
  }

  return { manifest, isReady, ensure }
}

let browserAssets: AsrAssets | null = null

/** Shared instance backed by the page's `fetch` and Cache Storage. */
export function getAsrAssets(): AsrAssets {
  if (!browserAssets) {
    browserAssets = createAsrAssets({
      fetch: globalThis.fetch.bind(globalThis),
      caches: globalThis.caches as unknown as CacheStorageLike,
    })
  }
  return browserAssets
}

export async function isBaseVoiceReady(assets: AsrAssets = getAsrAssets()): Promise<boolean> {
  return assets.isReady(BASE_VOICE_KEYS)
}
