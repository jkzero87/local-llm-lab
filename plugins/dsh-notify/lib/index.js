// dsh-notify: one desktop notification when the agent needs Juan, nothing else.
//  - approval/request: always (the agent is blocked waiting for an answer).
//  - turn/end with reason "completed": only if the turn took >= minTurnMs.
// Observes only: the approval listener always returns next(), so it never answers or blocks a request.
import { spawn } from 'node:child_process'

export const name = 'dsh-notify'

const NOTIFY_SEND = '/usr/bin/notify-send'

function notify(title, body) {
  try {
    const child = spawn(NOTIFY_SEND, ['-a', 'DeepSeek Harness', title, body], { stdio: 'ignore', detached: true })
    child.on('error', () => {})
    child.unref()
  } catch {
    // notifications are best effort; never break the agent
  }
}

function label(session) {
  const title = typeof session?.title === 'string' && session.title.trim() !== '' ? session.title.trim() : ''
  if (title) return title.length > 60 ? `${title.slice(0, 57)}...` : title
  return typeof session?.id === 'string' ? `session ${session.id.slice(0, 8)}` : 'session'
}

function seconds(ms) {
  const s = Math.round(ms / 1000)
  return s >= 60 ? `${Math.floor(s / 60)} min ${s % 60} s` : `${s} s`
}

export function apply(ctx, config = {}) {
  const minTurnMs = Number.isFinite(Number(config.minTurnMs)) ? Number(config.minTurnMs) : 30000
  const send = typeof config.notify === 'function' ? config.notify : notify
  // turn/start marks the start of a turn; if it was missed (plugin loaded mid-turn), the first event seen does.
  const started = new Map()

  ctx.on('session/event', (session, event) => {
    const id = session?.id
    if (id === undefined) return
    if (event?.type === 'turn/start') {
      started.set(id, Date.now())
      return
    }
    if (event?.type !== 'turn/end') {
      if (!started.has(id)) started.set(id, Date.now())
      return
    }
    const begin = started.get(id)
    started.delete(id)
    if (event.data?.reason?.kind !== 'completed' || begin === undefined) return
    const took = Date.now() - begin
    if (took >= minTurnMs) send('Agent finished', `${label(session)} · ${seconds(took)}`)
  })

  ctx.on('session/disposed', (session) => {
    if (session?.id !== undefined) started.delete(session.id)
  })

  ctx.on('approval/request', (req, next) => {
    const why = req?.displayReason || req?.reason || ''
    send('Permission needed', `${req?.toolName ?? 'tool'}${why ? `: ${String(why).slice(0, 120)}` : ''}`)
    return next()
  })
}
