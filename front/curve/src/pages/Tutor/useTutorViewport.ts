import { useCallback, useLayoutEffect, useRef, useState } from 'react'

export function useTutorViewport(sessionId: string | null, loading: boolean, sending: boolean) {
  const pageRef = useRef<HTMLDivElement>(null)
  const areaRef = useRef<HTMLDivElement>(null)
  const threadRef = useRef<HTMLDivElement>(null)
  const [showLatest, setShowLatest] = useState(false)
  const following = useRef(true)

  // A soft keyboard can pan and shrink the visual viewport without changing dvh.
  useLayoutEffect(() => {
    const viewport = window.visualViewport
    const page = pageRef.current
    if (!viewport || !page) return
    const fit = () => {
      if (viewport.scale !== 1) return
      page.style.height = `${viewport.height}px`
      page.style.top = `${viewport.offsetTop}px`
    }
    fit()
    viewport.addEventListener('resize', fit)
    viewport.addEventListener('scroll', fit)
    return () => {
      viewport.removeEventListener('resize', fit)
      viewport.removeEventListener('scroll', fit)
    }
  }, [])

  const jumpToLatest = useCallback(() => {
    following.current = true
    setShowLatest(false)
    const area = areaRef.current
    if (area) area.scrollTop = area.scrollHeight
  }, [])

  useLayoutEffect(jumpToLatest, [sessionId, loading, jumpToLatest])
  useLayoutEffect(() => {
    if (sending) jumpToLatest()
  }, [sending, jumpToLatest])

  // An attachment or a growing draft resizes the scroll area. Streaming,
  // suggestions and loaded images resize its contents. Respect manual scroll.
  useLayoutEffect(() => {
    const area = areaRef.current
    const thread = threadRef.current
    if (!area || !thread) return
    const observer = new ResizeObserver(() => {
      if (following.current || area.scrollHeight <= area.clientHeight) jumpToLatest()
    })
    observer.observe(area)
    observer.observe(thread)
    return () => observer.disconnect()
  }, [jumpToLatest])

  function onScroll() {
    const area = areaRef.current
    if (!area) return
    following.current = area.scrollHeight - area.clientHeight - area.scrollTop < 36
    setShowLatest(!following.current)
  }

  return { pageRef, areaRef, threadRef, onScroll, jumpToLatest, showLatest }
}
