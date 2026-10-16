/**
 * web_fetch with focus for the standard-light preset: fetch a page through ctx.web and return only the sections
 * relevant to an optional `query` (BM25 over h1-h4 sections, original order, "[... N secciones omitidas]" gaps),
 * within a token budget. Without query, or when no section matches, return the cleaned text up to a fallback budget;
 * raw HTML is never returned.
 *
 * Registered from the preset scope, so it shadows a global web_fetch for agents bound to the preset (dsh-tools:
 * "Scoped registrations shadow globals"). It imports nothing: the tool definition is built in the shape shared by
 * dsh-tools 0.1.7-rc.2 and 0.2.1-alpha.2 (name, description, JSON Schema parameters, output {schema, render}, execute).
 * Tokens are estimated as characters / charsPerToken.
 */

export const name = 'web-fetch-focus'
export const inject = ['tools', 'web']

const DEFAULTS = { budgetTokens: 1200, fallbackTokens: 3000, charsPerToken: 3.5, timeoutMs: 20000, maxSourceChars: 800000 }

const DROP_TAGS = new Set(['script', 'style', 'noscript', 'nav', 'header', 'footer', 'aside', 'form', 'iframe', 'svg',
  'button', 'figure', 'template', 'select', 'textarea', 'canvas', 'video', 'audio', 'object', 'embed'])
const DROP_HINTS = /(^|[^a-z0-9])(menu|nav|navbar|footer|sidebar|breadcrumb|cookie|share|social|related|newsletter|advert|publicidad|comment|mw-panel|mw-head|navbox|catlinks|reflist|references)([^a-z0-9]|$)/i
const VOID_TAGS = new Set(['area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta', 'param', 'source',
  'track', 'wbr'])
const HEADINGS = new Set(['h1', 'h2', 'h3', 'h4'])
const BLOCKS = new Set(['h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'p', 'li', 'blockquote', 'td', 'th', 'dd', 'dt', 'div',
  'section', 'article', 'main', 'tr', 'ul', 'ol', 'table', 'pre'])
const RAW_TEXT = new Set(['script', 'style', 'textarea', 'title'])
const STOPWORDS = new Set(('a al de del el la las los lo un una unos unas y o u en con por para que se su sus es son ' +
  'fue ser como mas más ya le les the of and or in on at to for is are was were be by an a with from as this that it its').split(' '))
const ENTITIES = { amp: '&', lt: '<', gt: '>', quot: '"', apos: "'", nbsp: ' ', laquo: '«', raquo: '»', ndash: '–',
  mdash: '—', hellip: '…', iexcl: '¡', iquest: '¿', aacute: 'á', eacute: 'é', iacute: 'í', oacute: 'ó', uacute: 'ú',
  Aacute: 'Á', Eacute: 'É', Iacute: 'Í', Oacute: 'Ó', Uacute: 'Ú', ntilde: 'ñ', Ntilde: 'Ñ', uuml: 'ü', Uuml: 'Ü',
  ouml: 'ö', Ouml: 'Ö', ordm: 'º', ordf: 'ª', deg: '°', lsquo: '‘', rsquo: '’', ldquo: '“', rdquo: '”', middot: '·',
  bull: '•', copy: '©', reg: '®', euro: '€' }
const BM25_K1 = 1.5
const BM25_B = 0.75

/** Decode HTML character references; unknown named references stay as written. */
export function decodeEntities(text) {
  return text.replace(/&(#x[0-9a-f]+|#\d+|[a-z]+);/gi, (whole, ref) => {
    if (ref[0] === '#') {
      const code = ref[1] === 'x' || ref[1] === 'X' ? parseInt(ref.slice(2), 16) : parseInt(ref.slice(1), 10)
      return Number.isFinite(code) && code > 0 && code < 0x110000 ? String.fromCodePoint(code) : whole
    }
    return Object.hasOwn(ENTITIES, ref) ? ENTITIES[ref] : whole
  })
}

function attr(tagText, key) {
  const m = new RegExp(`\\s${key}\\s*=\\s*("([^"]*)"|'([^']*)'|([^\\s>]+))`, 'i').exec(tagText)
  return m ? (m[2] ?? m[3] ?? m[4] ?? '') : ''
}

/**
 * Text blocks of the page content in page order: [{kind: 'h'|'p', text}]. Drops scripts, styles, menus, header,
 * footer and sidebars; keeps the largest main/article when it holds at least 30% of the page text.
 */
export function cleanBlocks(html) {
  const stack = [] // {tag, drop, container}
  const blocks = [] // {kind, text, containers}
  let buf = ''
  let containerSeq = 0
  const dropping = () => stack.some(e => e.drop)
  const flush = (kind) => {
    const text = decodeEntities(buf).replace(/\s+/g, ' ').trim()
    buf = ''
    if (!text) return
    blocks.push({ kind, text, containers: stack.filter(e => e.container !== undefined).map(e => e.container) })
  }
  const lower = html.toLowerCase()
  const tagRe = /<!--[\s\S]*?-->|<!\[CDATA\[[\s\S]*?\]\]>|<![^>]*>|<\/?([a-zA-Z][a-zA-Z0-9-]*)((?:[^>"']|"[^"]*"|'[^']*')*)>/g
  let pos = 0
  let m
  while ((m = tagRe.exec(html)) !== null) {
    if (!dropping()) buf += html.slice(pos, m.index)
    pos = tagRe.lastIndex
    const tag = m[1]?.toLowerCase()
    if (!tag) continue // comment, doctype or CDATA
    const closing = m[0][1] === '/'
    if (!closing && RAW_TEXT.has(tag)) {
      // skip raw-text content up to its closing tag
      const end = lower.indexOf(`</${tag}`, pos)
      const close = end < 0 ? html.length : html.indexOf('>', end) + 1 || html.length
      pos = close
      tagRe.lastIndex = close
      continue
    }
    if (closing) {
      const idx = stack.map(e => e.tag).lastIndexOf(tag)
      if (idx < 0) continue
      if (BLOCKS.has(tag) && !dropping()) flush(HEADINGS.has(tag) ? 'h' : 'p')
      stack.length = idx
      continue
    }
    if (tag === 'br' && !dropping()) { buf += '\n'; continue }
    if (VOID_TAGS.has(tag) || m[0].endsWith('/>')) continue
    if (BLOCKS.has(tag) && !dropping()) flush('p')
    const hint = `${attr(m[0], 'class')} ${attr(m[0], 'id')} ${attr(m[0], 'role')}`
    const drop = DROP_TAGS.has(tag) || (!['html', 'body', 'main', 'article'].includes(tag) && DROP_HINTS.test(hint))
    stack.push({ tag, drop, container: tag === 'main' || tag === 'article' ? ++containerSeq : undefined })
  }
  if (!dropping()) buf += html.slice(pos)
  flush('p')
  // merge consecutive identical texts and drop exact repeats of paragraphs
  const seen = new Set()
  const unique = blocks.filter(b => {
    if (b.kind === 'h') return true
    if (seen.has(b.text)) return false
    seen.add(b.text)
    return true
  })
  const total = unique.reduce((n, b) => n + b.text.length, 0)
  const perContainer = new Map()
  for (const b of unique) for (const c of b.containers) perContainer.set(c, (perContainer.get(c) ?? 0) + b.text.length)
  let best
  for (const [c, n] of perContainer) if (best === undefined || n > perContainer.get(best)) best = c
  const kept = best !== undefined && perContainer.get(best) >= 0.3 * total
    ? unique.filter(b => b.containers.includes(best))
    : unique
  return kept.map(({ kind, text }) => ({ kind, text }))
}

/** Sections [{heading, body}] split at h1-h4; without headings, one section per paragraph. */
export function sectionsOf(blocks) {
  if (!blocks.some(b => b.kind === 'h')) return blocks.map(b => ({ heading: '', body: b.text }))
  const sections = []
  let heading = ''
  let body = []
  for (const b of blocks) {
    if (b.kind === 'h') {
      if (heading || body.length) sections.push({ heading, body: body.join('\n') })
      heading = b.text
      body = []
    } else {
      body.push(b.text)
    }
  }
  if (heading || body.length) sections.push({ heading, body: body.join('\n') })
  return sections
}

function fold(text) {
  return text.toLowerCase().normalize('NFD').replace(/\p{Mn}/gu, '')
}

function terms(text) {
  return (fold(text).match(/[\p{L}\p{N}_]+/gu) ?? []).filter(t => !STOPWORDS.has(t))
}

/** BM25 score of each section against the query. */
export function bm25Scores(sections, query) {
  const docs = sections.map(s => terms(`${s.heading}\n${s.body}`))
  const n = docs.length
  const avgdl = n ? docs.reduce((a, d) => a + d.length, 0) / n : 0
  const q = [...new Set(terms(query))]
  const df = new Map(q.map(t => [t, docs.filter(d => d.includes(t)).length]))
  return docs.map(d => {
    const tf = new Map()
    for (const t of d) tf.set(t, (tf.get(t) ?? 0) + 1)
    let score = 0
    for (const t of q) {
      const f = tf.get(t)
      if (!f || !df.get(t)) continue
      const idf = Math.log(1 + (n - df.get(t) + 0.5) / (df.get(t) + 0.5))
      score += idf * f * (BM25_K1 + 1) / (f + BM25_K1 * (1 - BM25_B + BM25_B * d.length / (avgdl || 1)))
    }
    return score
  })
}

function renderSection(s) {
  return s.heading ? `## ${s.heading}\n${s.body}` : s.body
}

/**
 * Focused text for one page. With a matching query: best BM25 sections within budgetTokens, in page order, gaps marked
 * "[... N secciones omitidas]". Otherwise the cleaned text cut at fallbackTokens.
 * @returns {{text: string, mode: 'focus'|'fallback', omitted: number, total: number}}
 */
export function focusText(sections, query, options = {}) {
  const { budgetTokens, fallbackTokens, charsPerToken } = { ...DEFAULTS, ...options }
  const tokens = (s) => Math.ceil(s.length / charsPerToken)
  const scores = query ? bm25Scores(sections, query) : []
  if (!query || scores.length === 0 || Math.max(...scores) === 0) {
    const full = sections.map(renderSection).join('\n\n')
    const limit = Math.floor(fallbackTokens * charsPerToken)
    const text = full.length > limit ? `${full.slice(0, limit)}\n[... texto cortado en ${fallbackTokens} tokens]` : full
    return { text, mode: 'fallback', omitted: 0, total: sections.length }
  }
  const order = scores.map((s, i) => i).sort((a, b) => scores[b] - scores[a])
  const chosen = new Set()
  let used = 0
  for (const i of order) {
    if (scores[i] <= 0) break
    const cost = tokens(renderSection(sections[i]))
    if (used + cost > budgetTokens) {
      if (chosen.size === 0) { chosen.add(i); used += cost }
      continue
    }
    chosen.add(i)
    used += cost
  }
  const out = []
  let skipped = 0
  sections.forEach((s, i) => {
    if (chosen.has(i)) {
      if (skipped) out.push(`[... ${skipped} secciones omitidas]`)
      skipped = 0
      out.push(renderSection(s))
    } else {
      skipped++
    }
  })
  if (skipped) out.push(`[... ${skipped} secciones omitidas]`)
  let text = out.join('\n\n')
  const limit = Math.floor(budgetTokens * charsPerToken)
  if (text.length > limit) text = `${text.slice(0, limit)}\n[... sección cortada por presupuesto]`
  return { text, mode: 'focus', omitted: sections.length - chosen.size, total: sections.length }
}

/** Sections of a fetched body: HTML is cleaned; plain text is split into paragraphs. */
export function sectionsOfBody(body) {
  if (body.kind === 'html') return sectionsOf(cleanBlocks(body.content))
  return body.content.split(/\n\s*\n/).map(p => p.trim()).filter(Boolean).map(p => ({ heading: '', body: p }))
}

function argsError(message) {
  const error = new Error(`web_fetch: ${message}`)
  error.name = 'WebFetchArgsError'
  return error
}

/** Plugin entry: registers web_fetch(url, query?) in the calling (preset) scope. */
export function apply(ctx, config = {}) {
  const options = { ...DEFAULTS, ...config }
  ctx.effect(() => ctx.tools.register({
    name: 'web_fetch',
    description: 'Fetch a specific HTTP(S) URL and return its readable text. Pass query to get only the sections you need.',
    parameters: {
      type: 'object',
      properties: {
        url: { type: 'string', description: 'The HTTP(S) URL to fetch.' },
        query: {
          type: 'string',
          description: "what you need from the page, e.g. 'Aterciopelados ciudad año de formación'. With query you get only the relevant sections.",
        },
      },
      required: ['url'],
    },
    output: {
      schema: {
        type: 'object',
        additionalProperties: false,
        properties: {
          url: { type: 'string' },
          statusCode: { type: 'integer' },
          mode: { type: 'string' },
          omitted: { type: 'integer' },
          total: { type: 'integer' },
          text: { type: 'string' },
        },
        required: ['url', 'statusCode', 'mode', 'omitted', 'total', 'text'],
      },
      render: (_args, value) => [{
        type: 'text',
        text: `${value.text}\n\n[web_fetch] ${value.url} — HTTP ${value.statusCode} — secciones omitidas: ${value.omitted} de ${value.total}`,
      }],
    },
    async execute(args, exec) {
      if (args === null || typeof args !== 'object') throw argsError('arguments must be an object with url')
      const { url, query } = args
      if (typeof url !== 'string' || !/^https?:\/\//i.test(url)) throw argsError('url must be an http(s) URL')
      if (query !== undefined && typeof query !== 'string') throw argsError('query must be a string')
      const timeout = AbortSignal.timeout(options.timeoutMs)
      const signal = exec?.signal ? AbortSignal.any([exec.signal, timeout]) : timeout
      let result
      try {
        result = await ctx.web.fetch({ url }, signal)
      } catch (error) {
        if (timeout.aborted) throw new Error(`web_fetch: no response from ${url} within ${options.timeoutMs / 1000} s`)
        throw new Error(`web_fetch: could not fetch ${url}: ${error instanceof Error ? error.message : String(error)}`)
      }
      const body = result.body
      if (!body || (body.kind !== 'html' && body.kind !== 'text') || typeof body.content !== 'string') {
        throw new Error(`web_fetch: ${url} returned ${body?.kind ?? 'no'} content, not HTML or text`)
      }
      const content = body.content.slice(0, options.maxSourceChars)
      const focused = focusText(sectionsOfBody({ kind: body.kind, content }), query?.trim() || '', options)
      return { url: result.url ?? url, statusCode: result.statusCode ?? 0, ...focused }
    },
  }))
}
