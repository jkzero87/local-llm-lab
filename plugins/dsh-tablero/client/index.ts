/**
 * dsh-tablero — browser half: one session-header chip showing active tablero tasks,
 * plus a right-sidebar "Tablero" tab listing tasks.
 *
 * The chip talks to the tablero HTTP service directly (read-only): poll
 * /tasks?active=1 every 3 s, keep the last result (null on fetch error), and
 * render lineFor(tasks) — "tablero: idle" on no tasks, "tablero: off" on error.
 * Clicking the chip opens the registered "tablero" tab through the sidebarRight
 * face (`ctx.sidebarRight.openTab('tablero')`).
 *
 * The tab body polls /tasks every 3 s and shows running tasks first, then the 8
 * most recent finished ones, rendered as an HTML table from tableRows. On fetch
 * error it shows "tablero: off".
 */
import type { Context as ClientContext } from '@deepseek-ai/cordis'
import * as React from 'react'
import { useEffect, useState } from 'react'
import { lineFor, tableRows } from './format.js'
import type {} from '@deepseek-ai/dsh-client-ui-slots'
import type {} from '@deepseek-ai/dsh-client-ui-sidebar-right/client'

const CHIP_URL = 'http://127.0.0.1:8097/tasks?active=1'
const BOARD_URL = 'http://127.0.0.1:8097/tasks'
const POLL_MS = 3_000
const MAX_FINISHED = 8

const MUTED_STYLE: React.CSSProperties = {
  fontSize: 12,
  color: '#f59e0b',
  whiteSpace: 'nowrap',
}

const TABLE_STYLE: React.CSSProperties = {
  borderCollapse: 'collapse',
  fontSize: 11,
  lineHeight: '1.4',
  width: '100%',
}

const CELL_STYLE: React.CSSProperties = {
  borderBottom: '1px solid rgba(127, 127, 127, 0.2)',
  padding: '2px 4px',
  textAlign: 'left',
  verticalAlign: 'top',
}

const TASK_CELL_STYLE: React.CSSProperties = {
  ...CELL_STYLE,
  maxWidth: 140,
  overflow: 'hidden',
  textOverflow: 'ellipsis',
  whiteSpace: 'nowrap',
}

interface TaskView {
  source?: string
  repo?: string
  status?: string | null
  pct?: number | null
  eta_s?: number | null
  eta_range?: [number, number] | null
  elapsed_s?: number | null
  tool_calls?: number | null
  step?: number | null
  steps_total?: number | null
  task_id?: string
  end_ts?: number | null
  start_ts?: number | null
}

/** Poll a tablero URL into tasks, null on error or malformed body. */
function useTasks(url: string): TaskView[] | null {
  const [tasks, setTasks] = useState<TaskView[] | null>(null)

  useEffect(() => {
    let alive = true
    const tick = async () => {
      try {
        const res = await fetch(url)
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
  }, [url])

  return tasks
}

function TableroChip({ onOpen }: { onOpen: () => void }): React.ReactElement | null {
  const tasks = useTasks(CHIP_URL)

  if (tasks !== null && tasks.length === 0) return null
  return React.createElement('span', {
    style: { ...MUTED_STYLE, cursor: 'pointer' },
    onClick: onOpen,
    title: 'Open the Tablero tab',
  }, lineFor(tasks))
}

function sortedBoardTasks(tasks: TaskView[]): TaskView[] {
  const running = tasks.filter(t => t?.status === 'running')
  const finished = tasks
    .filter(t => t?.status !== 'running')
    .sort((a, b) => ((b?.end_ts ?? b?.start_ts ?? 0) as number) - ((a?.end_ts ?? a?.start_ts ?? 0) as number))
    .slice(0, MAX_FINISHED)
  return [...running, ...finished]
}

function TableroTab(): React.ReactElement {
  const tasks = useTasks(BOARD_URL)

  if (tasks === null) {
    return React.createElement('div', { style: MUTED_STYLE }, 'tablero: off')
  }
  if (tasks.length === 0) {
    return React.createElement('div', { style: MUTED_STYLE }, 'tablero: idle')
  }
  const rows = tableRows(sortedBoardTasks(tasks))
  return React.createElement('div', { style: { padding: 8, overflowX: 'auto' } },
    React.createElement('table', { style: TABLE_STYLE },
      rows.map((row, i) => React.createElement('tr', { key: i },
        row.map((cell, j) => React.createElement(i === 0 ? 'th' : 'td', {
          key: j,
          style: j === row.length - 1 ? TASK_CELL_STYLE : CELL_STYLE,
        }, cell))))))
}

/** Required services: the slot registry, the right Sidebar tab registry, and the navigation face. */
export const inject = ['slots', 'sidebarRight', 'sidebarRightTabs']

/**
 * Client plugin body: register the tablero chip in the session-header actions band,
 * the "tablero" tab type, and its body in the `sidebar.right.pane.tab` seat.
 * @param ctx - client root context.
 */
export function apply(ctx: ClientContext): void {
  ctx.effect(() => ctx.sidebarRightTabs.register({
    id: 'tablero',
    kind: 'tablero',
    priority: 'builtin',
    title: () => 'Tablero',
  }), 'tablero: tab type')

  ctx.slots.inject('sidebar.right.pane.tab', () => ctx.slots.register({
    name: 'sidebar.right.pane.tab',
    key: 'tablero',
  }, TableroTab))

  ctx.slots.inject('conversation.session.header.actions', () => ctx.slots.register({
    name: 'conversation.session.header.actions',
    id: 'tablero',
    inject: () => ({ onOpen: () => ctx.sidebarRight.openTab('tablero') }),
    // Late band: after the shipped entries (preset/jobs/agents sit at -10..20).
    order: 100,
  }, TableroChip))
}
