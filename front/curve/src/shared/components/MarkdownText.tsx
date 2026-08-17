import type { ElementType } from 'react'
import { Box } from '@mui/material'
import type { SxProps, Theme } from '@mui/material/styles'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { tokens } from '../../theme/tokens'

export type MarkdownTextVariant = 'body' | 'compact' | 'heading' | 'inline'

export interface MarkdownTextProps {
  children: string
  variant?: MarkdownTextVariant
  color?: string
  component?: ElementType
  sx?: SxProps<Theme>
}

/**
 * Safe rendering boundary for student-visible text produced by an LLM.
 * ReactMarkdown does not execute raw HTML unless rehype-raw is explicitly
 * enabled, so model output can use Markdown without becoming injectable HTML.
 */
export function MarkdownText({
  children,
  variant = 'body',
  color = tokens.fg,
  component,
  sx,
}: MarkdownTextProps) {
  const inline = variant === 'inline'
  const compact = variant === 'compact'
  const heading = variant === 'heading'

  return (
    <Box
      component={component ?? (inline ? 'span' : 'div')}
      dir="auto"
      sx={[
        {
          color,
          fontSize: heading ? 17 : compact ? 12.5 : 13.5,
          fontWeight: heading ? 800 : 'inherit',
          lineHeight: heading ? 1.7 : compact ? 1.8 : 2,
          overflowWrap: 'anywhere',
          '& > :first-of-type': { mt: 0 },
          '& > :last-child': { mb: 0 },
          '& p': { m: inline ? 0 : '0 0 0.7em', display: inline ? 'inline' : 'block' },
          '& h1, & h2, & h3, & h4, & h5, & h6': {
            m: inline ? 0 : '0.8em 0 0.35em',
            display: inline ? 'inline' : 'block',
            fontSize: heading ? 'inherit' : '1.08em',
            fontWeight: 800,
            lineHeight: 1.7,
          },
          '& ul, & ol': {
            m: inline ? 0 : '0.45em 0',
            paddingInlineStart: inline ? 0 : '1.5em',
          },
          '& li': { mb: inline ? 0 : '0.2em' },
          '& blockquote': {
            m: inline ? 0 : '0.7em 0',
            paddingInlineStart: inline ? 0 : '0.85em',
            borderInlineStart: inline ? 'none' : `3px solid ${tokens.border}`,
            color: tokens.navySoft,
          },
          '& code': {
            px: '0.3em',
            py: '0.08em',
            borderRadius: '5px',
            backgroundColor: tokens.aquaPale,
            fontFamily: 'ui-monospace, SFMono-Regular, Menlo, monospace',
            unicodeBidi: 'isolate',
          },
          '& pre': {
            m: inline ? 0 : '0.7em 0',
            p: inline ? 0 : '10px 12px',
            overflowX: 'auto',
            borderRadius: '10px',
            backgroundColor: tokens.aquaPale,
            textAlign: 'start',
            '& code': { p: 0, backgroundColor: 'transparent' },
          },
          '& a': { color: tokens.tealDark, textDecorationThickness: '1px' },
          '& table': {
            width: '100%',
            my: inline ? 0 : '0.7em',
            borderCollapse: 'collapse',
            fontSize: '0.92em',
          },
          '& th, & td': { p: '6px 8px', border: `1px solid ${tokens.border}`, textAlign: 'start' },
          '& hr': { my: inline ? 0 : '0.8em', border: 0, borderTop: `1px solid ${tokens.border}` },
        },
        ...(Array.isArray(sx) ? sx : sx ? [sx] : []),
      ]}
    >
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        allowedElements={inline ? ['a', 'strong', 'em', 'code', 'del', 'br'] : undefined}
        unwrapDisallowed={inline}
        components={{
          a: ({ children: linkChildren, ...props }) => (
            <a {...props} target="_blank" rel="noreferrer">
              {linkChildren}
            </a>
          ),
          code: ({ children: codeChildren, ...props }) => <code {...props} dir="ltr">{codeChildren}</code>,
          pre: ({ children: preChildren, ...props }) => <pre {...props} dir="ltr">{preChildren}</pre>,
        }}
      >
        {children}
      </ReactMarkdown>
    </Box>
  )
}
