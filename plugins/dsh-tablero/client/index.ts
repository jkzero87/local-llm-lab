/**
 * dsh-tablero — browser half: one session-header chip showing active tablero tasks.
 *
 * The chip talks to the tablero HTTP service directly (read-only): poll
 * /tasks?active=1 every 3 s, keep the last result (null on fetch error), and
 * render lineFor(tasks) — "tablero: idle" on no tasks, "tablero: off" on error.
 */
import type { Context as ClientContext } from '@deepseek-ai/cordis'
import * as React from 'react'
import { useEffect, useState } from 'react'
import { lineFor } from './format.js'
import type {} from '@deepseek-ai/dsh-client-ui-slots'

const URL = 'http://127.0.0.1:8097/tasks?active=1'
const POLL_MS = 3_000

const MUTED_STYLE: React.CSSProperties = {
  fontSize: 12,
  color: '#8a8a8a',
  opacity: 0.8,
  whiteSpace: 'nowrap',
  cursor: 'default',
}

interface TaskView {
  source?: string
  repo?: string
  pct?: number | null
  eta_s?: number | null
  elapsed_s?: number | null
  step?: number | null
  steps_total?: number | null
}

function TableroChip(): React.ReactElement | null {
  const [tasks, setTasks] = useState<TaskView[] | null>(null)

  useEffect(() => {
    let alive = true
    const tick = async () => {
      try {
        const res = await fetch(URL)
        if (!res.ok) throw new Error(`tablero: HTTP ${res.status}`)
        const data = await res.json()
        const next = Array.isArray(data?.tasks) ? data.tasks : null
        if (alive) setTasks(next)
      } catch {
        if (alive) setTasks(null)
      }
    }
    tick()
    const timer = setInterval(tick, POLL_MS)
    return () => {
      alive = false
      clearInterval(timer)
    }
  }, [])

  if (tasks !== null && tasks.length === 0) return null
  return React.createElement('span', { style: MUTED_STYLE }, lineFor(tasks))
}

/** Required services: the slot registry. */
export const inject = ['slots']

/**
 * Client plugin body: register the tablero chip in the session-header actions band.
 * @param ctx - client root context.
 */
export function apply(ctx: ClientContext): void {
  ctx.slots.inject('conversation.session.header.actions', () => ctx.slots.register({
    name: 'conversation.session.header.actions',
    id: 'tablero',
    // Late band: after the shipped entries (preset/jobs/agents sit at -10..20).
    order: 100,
  }, TableroChip))
}
