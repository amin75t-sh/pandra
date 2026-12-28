import { useCallback, useEffect, useRef, useState } from 'react'
import { uploadTutorImage, type TutorUpload } from '../../shared/api/tutorApi'
import { ApiError, errorMessage } from '../../shared/api/client'
import { useToast } from '../../shared/components/Toast'

/** Keep the last successful upload until its replacement is ready. */
export function useTutorImage(sessionId: string | null) {
  const toast = useToast()
  const [pendingImage, setPendingImage] = useState<TutorUpload | null>(null)
  const [preview, setPreview] = useState<string | null>(null)
  const request = useRef<AbortController | null>(null)

  const cancel = useCallback(() => {
    request.current?.abort()
    request.current = null
    setPreview(null)
  }, [])

  useEffect(() => {
    setPendingImage(null)
    setPreview(null)
    return () => request.current?.abort()
  }, [sessionId])

  useEffect(() => {
    if (preview) return () => URL.revokeObjectURL(preview)
  }, [preview])

  async function upload(file: File) {
    request.current?.abort()
    const controller = new AbortController()
    request.current = controller
    setPreview(URL.createObjectURL(file))
    try {
      const result = await uploadTutorImage(file, controller.signal)
      if (!controller.signal.aborted) setPendingImage(result)
    } catch (error) {
      // The payment sheet explains a 402. A cancellation is intentional.
      if (controller.signal.aborted || (error instanceof ApiError && error.status === 402)) return
      toast.show(errorMessage(error, 'بارگذاری عکس ناموفق بود. دوباره امتحان کن.'))
    } finally {
      if (request.current === controller) {
        request.current = null
        setPreview(null)
      }
    }
  }

  return { pendingImage, setPendingImage, preview, upload, cancel }
}
