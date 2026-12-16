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
 *
 * Before scoring, boilerplate sections are dropped (isJunkSection): tag boxes, "read more" blocks and name/link lists.
 * List pages (isListPage) are skimmed instead: heading plus the first two sentences of every list item, in order,
 * within skimBudgetTokens, and BM25-best sections fill what is left. Reason (2026-10-16, sessions 6ead7921/60623d02):
 * with the model's real list queries ("lista ... nombres ciudad año") BM25 picked the "MÁS SOBRE: ..." tag box,
 * "Siga leyendo:" and titles, dropped every band section, and the model answered "Kraken — Bucaramanga".
 */

export const name = 'web-fetch-focus'
export const inject = ['tools', 'web']

const DEFAULTS = { budgetTokens: 1200, skimBudgetTokens: 1600, fallbackTokens: 3000, charsPerToken: 3.5, timeoutMs: 20000,
  maxSourceChars: 800000 }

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
// Boilerplate headings (Spanish and English news sites): tag boxes, "read more", related links, sharing.
const JUNK_HEADING = /^\s*(m[aá]s sobre|siga leyendo|sigue leyendo|te puede interesar|tambi[eé]n te puede|relacionad|art[ií]culos relacionados|etiquetas|tags?\b|compartir|comparte|lea tambi[eé]n|lee tambi[eé]n|m[aá]s noticias|m[aá]s de m[uú]sica|webs de|related|read more|share)/i
// A section is a name/link list when it has at least LIST_MIN_SEPARATORS '•', '|' or '·' separators, or at least
// LIST_MIN_COMMA_ITEMS comma-separated items averaging at most LIST_MAX_ITEM_WORDS words, and at most
// LIST_MAX_SENTENCES sentence ends: names joined by separators, not prose.
const LIST_MIN_SEPARATORS = 4
const LIST_MIN_COMMA_ITEMS = 6
const LIST_MAX_ITEM_WORDS = 3
const LIST_MAX_SENTENCES = 1
// List page: at least LIST_MIN_ITEMS sibling sections at one heading level (or numbered/"(year)" item paragraphs),
// and a list cue ("10 bandas", top, lista, ranking, mejores, esenciales) in the page title or in the query, so long
// articles with many h2 chapters (Wikipedia biographies) keep the BM25 focus.
const LIST_MIN_ITEMS = 5
const LIST_CUE = /(\btop\b|\blista\b|\blistado\b|\branking\b|\bmejores\b|\besenciales\b|\b\d{1,2}\s+\p{L}{3,})/iu
const ITEM_PARAGRAPH = /^(\d{1,2}[.)]\s*\p{Lu}[^.!?]{0,60}|\p{Lu}[^.!?]{0,60}\(\d{4}\))$/u
const SKIM_SENTENCES = 2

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
  const flush = (kind, level = 0) => {
    const text = decodeEntities(buf).replace(/\s+/g, ' ').trim()
    buf = ''
    if (!text) return
    blocks.push({ kind, level, text, containers: stack.filter(e => e.container !== undefined).map(e => e.container) })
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
      if (BLOCKS.has(tag) && !dropping()) flush(HEADINGS.has(tag) ? 'h' : 'p', HEADINGS.has(tag) ? Number(tag[1]) : 0)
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
  return kept.map(({ kind, level, text }) => ({ kind, level, text }))
}

/**
 * Sections [{heading, level, body}] split at h1-h4; without headings, one section per paragraph. When at least
 * LIST_MIN_ITEMS paragraphs are numbered or "Name (year)" items, they become level-9 item headings.
 */
export function sectionsOf(blocks) {
  const items = blocks.filter(b => b.kind === 'p' && ITEM_PARAGRAPH.test(b.text)).length
  const marked = items >= LIST_MIN_ITEMS
    ? blocks.map(b => (b.kind === 'p' && ITEM_PARAGRAPH.test(b.text) ? { ...b, kind: 'h', level: 9 } : b))
    : blocks
  if (!marked.some(b => b.kind === 'h')) return marked.map(b => ({ heading: '', level: 0, body: b.text }))
  const sections = []
  let heading = ''
  let level = 0
  let body = []
  for (const b of marked) {
    if (b.kind === 'h') {
      if (heading || body.length) sections.push({ heading, level, body: body.join('\n') })
      heading = b.text
      level = b.level ?? 0
      body = []
    } else {
      body.push(b.text)
    }
  }
  if (heading || body.length) sections.push({ heading, level, body: body.join('\n') })
  return sections
}

/** Boilerplate: a junk heading, or a name/link list without prose (thresholds above). */
export function isJunkSection(section) {
  if (JUNK_HEADING.test(section.heading)) return true
  const text = `${section.heading} ${section.body}`.trim()
  const sentenceEnds = (text.match(/[.!?](\s|$)/g) ?? []).length
  if (sentenceEnds > LIST_MAX_SENTENCES) return false
  const separators = (text.match(/[•|·]/g) ?? []).length
  if (separators >= LIST_MIN_SEPARATORS) return true
  const items = text.split(',').map(t => t.trim()).filter(Boolean)
  const avgWords = items.reduce((n, t) => n + t.split(/\s+/).length, 0) / (items.length || 1)
  return items.length >= LIST_MIN_COMMA_ITEMS && avgWords <= LIST_MAX_ITEM_WORDS
}

/** Heading level of the list items when the page is a list page (see LIST_MIN_ITEMS, LIST_CUE); otherwise undefined. */
export function listLevel(sections, query) {
  const counts = new Map()
  for (const s of sections) if (s.heading && s.level && !isJunkSection(s)) counts.set(s.level, (counts.get(s.level) ?? 0) + 1)
  let best
  for (const [lv, n] of counts) if (n >= LIST_MIN_ITEMS && (best === undefined || n > counts.get(best))) best = lv
  if (best === undefined) return undefined
  const title = sections.find(s => s.level === 1)?.heading ?? ''
  return LIST_CUE.test(title) || LIST_CUE.test(query) ? best : undefined
}

function firstSentences(body, n) {
  const sentences = body.replace(/\s+/g, ' ').split(/(?<=[.!?…])\s+(?=[\p{Lu}¿¡"“‘«(])/u)
  return sentences.slice(0, n).join(' ')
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
export function focusText(allSections, query, options = {}) {
  const { budgetTokens, skimBudgetTokens, fallbackTokens, charsPerToken } = { ...DEFAULTS, ...options }
  const tokens = (s) => Math.ceil(s.length / charsPerToken)
  // The junk filter never empties the page: when every section looks like boilerplate (e.g. a JSON body served as a
  // single section), keep them all so scoring and selection still return text. When some sections survive, unchanged.
  const kept = allSections.filter(s => !isJunkSection(s))
  const sections = kept.length ? kept : allSections
  const junk = allSections.length - sections.length
  if (query && sections.length) {
    const level = listLevel(sections, query)
    if (level !== undefined) return skimText(sections, query, level, { skimBudgetTokens, tokens, charsPerToken, junk })
  }
  const scores = query ? bm25Scores(sections, query) : []
  if (!query || scores.length === 0 || Math.max(...scores) === 0) {
    const full = sections.map(renderSection).join('\n\n')
    const limit = Math.floor(fallbackTokens * charsPerToken)
    const text = full.length > limit ? `${full.slice(0, limit)}\n[... texto cortado en ${fallbackTokens} tokens]` : full
    return { text, mode: 'fallback', omitted: junk, total: allSections.length }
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
  return { text, mode: 'focus', omitted: allSections.length - chosen.size, total: allSections.length }
}

/**
 * List page: every item section at the list level as heading + its first SKIM_SENTENCES sentences, in page order,
 * within skimBudgetTokens; leftover budget expands the BM25-best sections to their full text.
 */
function skimText(sections, query, level, { skimBudgetTokens, tokens, charsPerToken, junk }) {
  const view = sections.map(s => (s.level === level ? `## ${s.heading}\n${firstSentences(s.body, SKIM_SENTENCES)}`.trim() : undefined))
  const shown = new Map()
  let used = 0
  view.forEach((v, i) => {
    if (v === undefined) return
    const cost = tokens(v)
    if (used + cost > skimBudgetTokens) return
    shown.set(i, v)
    used += cost
  })
  const scores = bm25Scores(sections, query)
  const order = scores.map((s, i) => i).filter(i => scores[i] > 0).sort((a, b) => scores[b] - scores[a])
  for (const i of order) {
    const full = renderSection(sections[i])
    const extra = tokens(full) - (shown.has(i) ? tokens(shown.get(i)) : 0)
    if (extra <= 0 || used + extra > skimBudgetTokens) continue
    shown.set(i, full)
    used += extra
  }
  const out = []
  let skipped = 0
  sections.forEach((s, i) => {
    if (shown.has(i)) {
      if (skipped) out.push(`[... ${skipped} secciones omitidas]`)
      skipped = 0
      out.push(shown.get(i))
    } else {
      skipped++
    }
  })
  if (skipped) out.push(`[... ${skipped} secciones omitidas]`)
  let text = out.join('\n\n')
  const limit = Math.floor(skimBudgetTokens * charsPerToken)
  if (text.length > limit) text = `${text.slice(0, limit)}\n[... cortado por presupuesto]`
  return { text, mode: 'skim', omitted: sections.length - shown.size + junk, total: sections.length + junk }
}

/** Sections of a fetched body: HTML is cleaned; plain text is split into paragraphs. */
export function sectionsOfBody(body) {
  if (body.kind === 'html') return sectionsOf(cleanBlocks(body.content))
  return body.content.split(/\n\s*\n/).map(p => p.trim()).filter(Boolean).map(p => ({ heading: '', level: 0, body: p }))
}

/**
 * True when the body text is JSON: trimmed content starts with '{' or '[' and parses. The fetch result carries no
 * content-type (dsh-web WebFetchResult: url, statusCode, body, truncated), so this body check is the only signal.
 */
export function isJsonBody(content) {
  const trimmed = content.trim()
  if (trimmed[0] !== '{' && trimmed[0] !== '[') return false
  try {
    JSON.parse(trimmed)
    return true
  } catch {
    return false
  }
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
      // JSON is data, not a page: no sections, no junk filter, no BM25 — return it as-is within the same
      // max-length cap applied to any body. mode 'raw', nothing omitted.
      if (isJsonBody(body.content)) {
        return { url: result.url ?? url, statusCode: result.statusCode ?? 0, text: body.content.slice(0, options.maxSourceChars), mode: 'raw', omitted: 0, total: 1 }
      }
      const content = body.content.slice(0, options.maxSourceChars)
      const focused = focusText(sectionsOfBody({ kind: body.kind, content }), query?.trim() || '', options)
      return { url: result.url ?? url, statusCode: result.statusCode ?? 0, ...focused }
    },
  }))
}
