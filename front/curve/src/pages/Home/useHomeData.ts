import { useCallback, useEffect, useState } from 'react'
import { listRoadmaps, getRoadmap } from '../../shared/api/roadmapApi'
import { firstOpenNode, mapListItemToCard } from '../../shared/api/roadmapMappers'
import type { Roadmap as RoadmapCardData } from '../../shared/types/roadmap'

type Difficulty = 'easy' | 'medium' | 'hard'
export interface HomeData {
  status: 'loading' | 'ready' | 'error' | 'empty'
  error: string | null
  roadmapCount: number
  totalSteps: number
  active: { roadmapId: string; title: string; subject: string | null } | null
  continueNode: { nodeId: string; header: string; difficulty: Difficulty } | null
  plan: { nodeId: string; header: string; difficulty: Difficulty; locked: boolean }[]
  teaser: RoadmapCardData[]
  reload: () => void
}

const EMPTY: Omit<HomeData, 'reload'> = {
  status: 'loading', error: null, roadmapCount: 0, totalSteps: 0,
  active: null, continueNode: null, plan: [], teaser: [],
}

export function useHomeData(): HomeData {
  const [state, setState] = useState<Omit<HomeData, 'reload'>>(EMPTY)

  const reload = useCallback(async () => {
    setState(EMPTY)
    try {
      const items = await listRoadmaps()
      if (items.length === 0) { setState({ ...EMPTY, status: 'empty' }); return }
      const latest = items[0]                       // backend sorts created_at desc
      const rm = await getRoadmap(latest.roadmap_id)
      const open = firstOpenNode(rm.nodes)
      setState({
        status: 'ready', error: null,
        roadmapCount: items.length, totalSteps: rm.nodes.length,
        active: { roadmapId: rm.roadmap_id, title: rm.roadmap_title || rm.user_request,
                  subject: rm.detected_subject },
        continueNode: open
          ? { nodeId: open.id, header: open.display_title?.trim() || open.header,
              difficulty: open.estimated_difficulty }
          : null,
        // Today's plan is the next few unfinished steps, not the first three.
        // Only the first of them is open; the rest unlock one by one.
        plan: rm.nodes.filter((n) => !n.completed).slice(0, 3).map((n, i) => ({
          nodeId: n.id, header: n.display_title?.trim() || n.header,
          difficulty: n.estimated_difficulty, locked: i > 0 && !n.has_lesson })),
        teaser: items.slice(0, 3).map(mapListItemToCard),
      })
    } catch (e) {
      setState({ ...EMPTY, status: 'error',
        error: e instanceof Error ? e.message : 'بارگذاری خانه ناموفق بود.' })
    }
  }, [])

  useEffect(() => { void reload() }, [reload])
  return { ...state, reload }
}
