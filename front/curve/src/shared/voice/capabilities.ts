/**
 * Feature detection for local voice input. Runs before rendering the mic
 * button so old browsers simply keep the text composer instead of throwing.
 */

/**
 * Minimal WebAssembly module using `v128.const` (SIMD128): validates only in
 * engines that support the SIMD proposal.
 */
const SIMD_PROBE = new Uint8Array([
  0x00, 0x61, 0x73, 0x6d, 0x01, 0x00, 0x00, 0x00, // magic + version
  0x01, 0x05, 0x01, 0x60, 0x00, 0x01, 0x7b, // type () -> v128
  0x03, 0x02, 0x01, 0x00, // one function of type 0
  0x0a, 0x16, 0x01, 0x14, 0x00, // code section, one body
  0xfd, 0x0c, // v128.const
  ...new Array<number>(16).fill(0),
  0x0b, // end
])

export interface VoiceEnv {
  navigator?: { mediaDevices?: { getUserMedia?: unknown } }
  AudioContext?: unknown
  webkitAudioContext?: unknown
  Worker?: unknown
  caches?: { open?: unknown }
  WebAssembly?: { validate?: (bytes: BufferSource) => boolean }
}

export function supportsVoiceInput(env: VoiceEnv = globalThis as VoiceEnv): boolean {
  try {
    const getUserMedia = env.navigator?.mediaDevices?.getUserMedia
    if (typeof getUserMedia !== 'function') return false
    if (typeof env.AudioContext !== 'function' && typeof env.webkitAudioContext !== 'function') {
      return false
    }
    if (typeof env.Worker !== 'function') return false
    if (!env.caches || typeof env.caches.open !== 'function') return false
    const validate = env.WebAssembly?.validate
    if (typeof validate !== 'function') return false
    return validate.call(env.WebAssembly, SIMD_PROBE) === true
  } catch {
    return false
  }
}
