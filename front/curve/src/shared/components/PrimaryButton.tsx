import Button from '@mui/material/Button'
import type { ButtonProps } from '@mui/material/Button'

/** Full-width large CTA — the app's primary button (design's MBtn). */
export function PrimaryButton(props: ButtonProps) {
  return (
    <Button
      variant="contained"
      size="large"
      fullWidth
      disableElevation
      {...props}
      sx={{ py: 1.4, borderRadius: 2, fontSize: 16, ...props.sx }}
    />
  )
}
