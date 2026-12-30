import { useLayoutEffect, useRef, useState } from 'react'
import { ApiError, errorMessage } from '../../shared/api/client'
import {
  readTurn,
  submitTurn,
  switchSubject,
  type Completed,
  type TurnRequest,
  type Waiting,
} from '../../shared/api/turnApi'
import { uploadTutorImage, type ChatSession } from '../../shared/api/tutorApi'
import { refreshBambooBalance } from '../../shared/hooks/useBambooBalance'
import { trackEvent } from '../../shared/api/analyticsApi'
import { activeVisit } from '../../shared/entry/visit'
import { useToast } from '../../shared/components/Toast'

type Input = Pick<TurnRequest, 'text' | 'focus' | 'correction_of' | 'voice_id' | 'attachment_id'> & {
  file?: File
  id?: string
}
type Options = {
  owner?: string
  session?: { id: string; revision: number }
  onSwitch?: (session: ChatSession) => void
  onDone: (result: Completed) => void
}

function remember(key: string, id?: string) {
  try {
    if (id) sessionStorage.setItem(key, id)
    else sessionStorage.removeItem(key)
  } catch {
    /* the in-memory receipt still works */
  }
}

export function useTurn({ owner, session, onSwitch, onDone }: Options) {
  const toast = useToast()
  const key = 'turn.' + owner + '.' + (session?.id || 'home')
  const [outgoing, setOutgoing] = useState<Input>()
  const [busy, setBusy] = useState(false)
  const [waiting, setWaiting] = useState<Waiting>()
  const [unresolved, setUnresolved] = useState<string>()
  const active = useRef<AbortController | null>(null)
  const request = useRef<TurnRequest | null>(null)
  const uploads = useRef(new WeakMap<File, string>())

  // Reset before Home's effect can resume a send on an existing account after OTP.
  useLayoutEffect(() => {
    setOutgoing(undefined)
    setWaiting(undefined)
    setUnresolved(undefined)
    setBusy(false)
    if (owner) {
      try {
        const previous = sessionStorage.getItem(key)
        if (previous) setUnresolved(previous)
      } catch {
        /* disabled storage */
      }
    }
    return () => {
      active.current?.abort()
      active.current = null
      request.current = null
      uploads.current = new WeakMap()
    }
  }, [key, owner])

  function cancel() {
    if (active.current) return
    setOutgoing(undefined)
    setWaiting(undefined)
    request.current = null
    remember(key)
    setUnresolved(undefined)
  }

  async function run(action: { input?: Input; subject?: string; receipt?: string }) {
    if (active.current || !owner || (action.subject && unresolved)) return
    const ac = new AbortController()
    active.current = ac
    const signal = ac.signal
    setBusy(true)
    let receipt = action.receipt
    try {
      if (action.input) {
        setOutgoing(action.input)
        const { file, id, ...input } = action.input
        const request_id = id ?? crypto.randomUUID()
        const input_kind = file || input.attachment_id ? 'photo' : input.voice_id ? 'voice' : 'text'
        trackEvent('send_attempt', { session_id: session?.id, meta: { request_id, input_kind } })
        if (file) {
          if (!uploads.current.has(file)) {
            trackEvent('upload_attempt', { meta: { input_kind, request_id } })
            try {
              const result = await uploadTutorImage(file, signal)
              if (signal.aborted) return
              uploads.current.set(file, result.attachment_id)
            } catch (e) {
              if (!signal.aborted) trackEvent('upload_error', { meta: { input_kind, request_id } })
              throw e
            }
          }
          input.attachment_id = uploads.current.get(file)
        }
        request.current = {
          ...input,
          request_id,
          session_id: session?.id,
          expected_revision: session?.revision,
          visit_id: activeVisit()?.visit_id,
        }
      }
      if (action.subject) {
        if (session) {
          const updated = await switchSubject(session.id, action.subject, session.revision, signal)
          if (signal.aborted) return
          onSwitch?.(updated)
          if (request.current) request.current.expected_revision = updated.subject_revision
        } else if (request.current) request.current.manual_subject = action.subject
        setWaiting(undefined)
      }
      const body = request.current
      if (!receipt && !body) return
      receipt ??= body!.request_id
      remember(key, receipt)
      let result = action.receipt ? await readTurn(receipt, signal) : await submitTurn(body!, signal)
      for (let count = 0; result?.status === 'processing' && count < 10; count++) {
        await new Promise((resolve) => setTimeout(resolve, 1800))
        if (signal.aborted) return
        result = await readTurn(receipt, signal)
      }
      if (signal.aborted) return
      if (!result) {
        setUnresolved(receipt)
        toast.show('پاسخ سرور با این نسخه سازگار نیست. وضعیت پیامت رو بررسی کن.')
        return
      }
      if (result.status === 'processing') {
        setUnresolved(receipt)
        return
      }
      remember(key)
      setUnresolved(undefined)
      if (result.status === 'done') {
        setOutgoing(undefined)
        request.current = null
        uploads.current = new WeakMap()
        refreshBambooBalance()
        onDone(result)
      } else if (body && result.choices?.length) setWaiting(result)
      else {
        setOutgoing(undefined)
        request.current = null
        toast.show('سؤال رو دوباره آماده کن و درسش رو مشخص کن.')
      }
    } catch (e) {
      if (signal.aborted) return
      const status = e instanceof ApiError ? e.status : 0
      if (receipt && (status === 0 || status === 408 || status >= 500)) {
        setUnresolved(receipt)
        if (!action.receipt) {
          active.current = null
          return await run({ receipt })
        }
      } else if (receipt) {
        setOutgoing(undefined)
        remember(key)
        setUnresolved(undefined)
        request.current = null
      } else if (action.input) setOutgoing(undefined)
      trackEvent('send_error', {
        session_id: session?.id,
        meta: {
          request_id: receipt ?? null,
          error_code: e instanceof ApiError ? e.code : 'SEND_ERROR',
        },
      })
      if (status !== 402 && status !== 401)
        toast.show(
          status === 404 || status === 405
            ? 'سرویس گفت‌وگو در دسترس نیست. نسخهٔ سرور رو بررسی کن.'
            : errorMessage(e),
        )
    } finally {
      if (active.current === ac) {
        active.current = null
        setBusy(false)
      }
    }
  }

  return {
    busy,
    outgoing: busy || waiting || unresolved ? outgoing : undefined,
    waiting,
    unresolved,
    cancel,
    send: (input: Input) => {
      if (!waiting && !unresolved) return run({ input })
    },
    choose: (subject: string) => run({ subject }),
    check: () => unresolved && run({ receipt: unresolved }),
  }
}
