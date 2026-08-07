import Button from '@mui/material/Button'
import type { ButtonProps } from '@mui/material/Button'
import { tokens } from '../../theme/tokens'

/** Full-width large CTA — the app's primary action (design's `.primary-btn`). */
export function PrimaryButton(props: ButtonProps) {
  return (
    <Button
      variant="contained"
      size="large"
      fullWidth
      disableElevation
      {...props}
      sx={{
        minHeight: tokens.tap,
        py: 1.4,
        borderRadius: '16px',
        fontWeight: 800,
        gap: '9px',
        ...props.sx,
      }}
    />
  )
}

/** Secondary flat action — aqua-soft fill, teal text (`.secondary-btn`). */
export function SecondaryButton(props: ButtonProps) {
  return (
    <Button
      variant="contained"
      size="large"
      fullWidth
      disableElevation
      {...props}
      sx={{
        minHeight: tokens.tap,
        py: 1.4,
        borderRadius: '16px',
        fontWeight: 800,
        gap: '9px',
        color: tokens.navySoft,
        bgcolor: tokens.aquaSoft,
        border: `1px solid rgba(15, 118, 110, 0.18)`,
        '&:hover': { bgcolor: tokens.aquaSoft },
        ...props.sx,
      }}
    />
  )
}

/** Destructive flat action — danger-soft fill, red text (`.danger-btn`). */
export function DangerButton(props: ButtonProps) {
  return (
    <Button
      variant="contained"
      size="large"
      fullWidth
      disableElevation
      {...props}
      sx={{
        minHeight: tokens.tap,
        py: 1.4,
        borderRadius: '16px',
        fontWeight: 800,
        gap: '9px',
        color: tokens.error1,
        bgcolor: tokens.dangerSoft,
        border: `1px solid rgba(220, 38, 38, 0.18)`,
        '&:hover': { bgcolor: tokens.dangerSoft },
        ...props.sx,
      }}
    />
  )
}
