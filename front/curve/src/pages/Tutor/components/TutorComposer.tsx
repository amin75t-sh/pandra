import { useRef, type RefObject } from 'react'
import { CircularProgress, InputBase } from '@mui/material'
import { Camera, Send, X } from 'lucide-react'
import { tutorMediaUrl } from '../../../shared/api/tutorApi'
import type { VoiceInputController } from '../../../shared/voice/useVoiceInput'
import type { useTutorImage } from '../useTutorImage'
import { VoiceComposerBar, VoiceMicButton } from './VoiceComposerBar'
import styles from '../TutorPage.module.css'

interface Props {
  draft: string
  draftRef: RefObject<HTMLTextAreaElement | null>
  onChange: (value: string) => void
  onSend: () => void
  disabled: boolean
  offline: boolean
  image: ReturnType<typeof useTutorImage>
  voice: VoiceInputController
}

export function TutorComposer({ draft, draftRef, onChange, onSend, disabled, offline, image, voice }: Props) {
  const fileInput = useRef<HTMLInputElement>(null)
  const { preview, pendingImage, cancel, upload, setPendingImage } = image
  const attachment = preview ?? pendingImage?.url
  const recording = voice.phase !== 'idle'
  const canSend = !disabled && !offline && !preview && !recording && (!!pendingImage || !!draft.trim())
  const pickPhoto = () => fileInput.current?.click()

  return (
    <form
      className={styles.composer}
      onSubmit={(event) => {
        event.preventDefault()
        if (canSend) onSend()
      }}
    >
      <input ref={fileInput} type="file" accept="image/*" hidden onChange={(event) => {
        const file = event.target.files?.[0]
        event.target.value = ''
        if (file) void upload(file)
      }} />
      <VoiceComposerBar voice={voice} />
      {attachment && (
        <div className={styles.attachment}>
          <img src={tutorMediaUrl(attachment)} alt="پیش‌نمایش عکس" />
          <div>
            <div role="status">{preview ? 'در حال بارگذاری عکس…' : 'عکس آمادهٔ ارسال است'}</div>
            {!preview && (
              <button type="button" className={styles.change} disabled={disabled || offline || recording}
                onClick={pickPhoto}>تغییر عکس</button>
            )}
          </div>
          <button type="button" className={styles.remove} aria-label={preview ? 'لغو بارگذاری' : 'حذف عکس'}
            onClick={() => preview ? cancel() : setPendingImage(null)} disabled={disabled || recording}>
            <X size={16} />
          </button>
        </div>
      )}
      <div className={styles.composeRow}>
        <div className={styles.field}>
          <button type="button" className={styles.camera} aria-label="افزودن عکس"
            onClick={pickPhoto} disabled={disabled || !!preview || offline || recording}>
            <Camera size={22} strokeWidth={1.85} />
          </button>
          <InputBase
            inputRef={draftRef}
            multiline
            maxRows={5}
            inputProps={{ 'aria-label': 'پیام', enterKeyHint: 'enter' }}
            placeholder={offline ? 'آفلاینی، متن ذخیره می‌شه' : attachment ? 'توضیح عکس (اختیاری)…' : 'سؤالت رو بنویس…'}
            autoComplete="off"
            value={draft}
            disabled={disabled || recording}
            onChange={(event) => onChange(event.target.value)}
            onKeyDown={(event) => {
              if (event.key !== 'Enter' || event.shiftKey || event.nativeEvent.isComposing
                || window.matchMedia('(pointer: coarse)').matches) return
              event.preventDefault()
              if (canSend) onSend()
            }}
            sx={{
              minWidth: 0, flex: 1, p: '12px 0', fontFamily: 'inherit',
              color: 'inherit', fontSize: 15, fontWeight: 450, lineHeight: '24px',
              '& textarea': { p: 0, scrollbarWidth: 'none' },
            }}
          />
          {attachment && voice.supported && (
            <VoiceMicButton voice={voice} inline disabled={disabled || !!preview} />
          )}
        </div>
        {!draft.trim() && !attachment && voice.supported ? (
          <VoiceMicButton voice={voice} disabled={disabled} />
        ) : (
          <button type="submit" className={styles.send} aria-label="ارسال" disabled={!canSend}>
            {preview ? <CircularProgress color="inherit" size={21} /> : <Send size={22} strokeWidth={1.9} />}
          </button>
        )}
      </div>
    </form>
  )
}
