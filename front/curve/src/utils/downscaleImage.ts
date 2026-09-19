/**
 * Shrink an image to `maxEdge` on its long side and re-encode it as JPEG.
 *
 * This does three jobs at once, and all three matter:
 *  - a 12MP phone photo becomes a few hundred KB, which is the difference
 *    between a usable and an unusable upload on a mobile connection;
 *  - an iPhone HEIC becomes a JPEG the backend can read, because the browser
 *    decodes it for us on the way into the canvas;
 *  - the canvas re-encode drops every EXIF tag, GPS coordinates included. These
 *    are photos teenagers take at home.
 */
export async function downscaleImage(file: File, maxEdge = 1600): Promise<Blob> {
  // Phone photos carry an EXIF orientation tag rather than pre-rotated pixel
  // data; without this, a portrait photo taken sideways decodes sideways and
  // stays sideways once the re-encode strips the tag that would have fixed
  // it on the other end. Unsupported browsers ignore the option rather than
  // failing.
  const bitmap = await createImageBitmap(file, { imageOrientation: 'from-image' })
  const scale = Math.min(1, maxEdge / Math.max(bitmap.width, bitmap.height))
  const width = Math.round(bitmap.width * scale)
  const height = Math.round(bitmap.height * scale)

  const canvas = document.createElement('canvas')
  canvas.width = width
  canvas.height = height
  const ctx = canvas.getContext('2d')
  if (!ctx) throw new Error('canvas unavailable')
  ctx.drawImage(bitmap, 0, 0, width, height)
  bitmap.close()

  return await new Promise<Blob>((resolve, reject) => {
    canvas.toBlob(
      (blob) => (blob ? resolve(blob) : reject(new Error('encode failed'))),
      'image/jpeg',
      0.85,
    )
  })
}
