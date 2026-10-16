// web_fetch con foco: paginas reales guardadas el 2026-10-16 y las 5 consultas que el modelo necesito ese dia.
// Run: node --test test/   (PAGES_DIR overrides ~/dsh-compare/focus_fetch/pages)
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { homedir } from 'node:os'
import { join } from 'node:path'
import { apply, cleanBlocks, focusText, sectionsOf } from '../lib/web-fetch-focus.mjs'

const PAGES = process.env.PAGES_DIR ?? join(homedir(), 'dsh-compare/focus_fetch/pages')
const fold = (t) => t.toLowerCase().normalize('NFD').replace(/\p{Mn}/gu, '').replace(/[ \t ]+/g, ' ')
// the fact may cross a line break but not a period or a heading ('#')
const FACTS = {
  'Aterciopelados ciudad año formación': [/se gestaba en bogota/, /aterciopelados[^.#]{0,200}(bogota|1990|1992)/, /(bogota|1990|1992)[^.#]{0,200}aterciopelados/],
  'I.R.A. Medellín 1985': [/se formo en 1985 en\s+medellin/, /\bi\.?\s?r\.?\s?a\b[^.#]{0,200}(medellin|1985)/],
  'Compañía Ilimitada 1973 Bogotá': [/compania ilimitada[^.#]{0,200}(1973|bogota)/, /(1973|bogota)[^.#]{0,200}compania ilimitada/],
  'Kraken Medellín Elkin Ramírez': [/kraken[^.#]{0,200}(medellin|medellinense|elkin)/, /(medellin|medellinense)[^.#]{0,200}kraken/],
  'número de presidente de Colombia': [/\b\d{1,2}\.?\s?º\s+presidente/, /presidente\s+(numero|n\.?\s?º)\s*\d+/, /\b\d{1,2}(st|nd|rd|th) president/],
}
// hits of the Python prototype at 1200 tokens (evaluate_20261016.txt): page -> queries whose fact it returned
const PROTOTYPE_HITS = {
  'colombiavisible.html': ['Aterciopelados ciudad año formación', 'I.R.A. Medellín 1985', 'Compañía Ilimitada 1973 Bogotá', 'Kraken Medellín Elkin Ramírez'],
  'diariolalibertad.html': ['Kraken Medellín Elkin Ramírez'],
  'kienyke.html': ['Kraken Medellín Elkin Ramírez'],
  'wikipedia_espriella.html': ['número de presidente de Colombia'],
}
const has = (text, patterns) => patterns.some(p => p.test(fold(text)))

for (const [page, expected] of Object.entries(PROTOTYPE_HITS)) {
  const html = readFileSync(join(PAGES, page), 'utf8')
  const sections = sectionsOf(cleanBlocks(html))
  for (const query of Object.keys(FACTS)) {
    test(`${page} · ${query}`, () => {
      const { text, mode } = focusText(sections, query, { budgetTokens: 1200 })
      const full = sections.map(s => `## ${s.heading}\n${s.body}`).join('\n\n')
      const inPage = has(full, FACTS[query])
      const hit = has(text, FACTS[query])
      assert.equal(hit, expected.includes(query), `hit=${hit} pageHasFact=${inPage} mode=${mode}`)
      if (mode === 'focus') assert.ok(text.length / 4 <= 1200, `${Math.ceil(text.length / 4)} tokens (chars/4) > 1200`)
      assert.ok(!/<\/?[a-z][^>]*>/i.test(text.slice(0, 2000)) || !/<(div|script|span)\b/i.test(text), 'no raw HTML')
    })
  }
}

test('sin query: texto limpio hasta el presupuesto de respaldo, sin HTML', () => {
  const sections = sectionsOf(cleanBlocks(readFileSync(join(PAGES, 'colombiavisible.html'), 'utf8')))
  const { text, mode } = focusText(sections, '', { fallbackTokens: 3000 })
  assert.equal(mode, 'fallback')
  assert.ok(text.length <= 3000 * 3.5 + 60)
  assert.ok(!/<(div|script|span|a)\b/i.test(text))
})

test('la tool registrada usa ctx.web, pasa query y pone la URL y las omitidas al final', async () => {
  let def
  const ctx = {
    effect: (fn) => fn(),
    tools: { register: (d) => { def = d; return () => {} } },
    web: { fetch: async ({ url }) => ({ url, statusCode: 200, body: { kind: 'html', content: readFileSync(join(PAGES, 'colombiavisible.html'), 'utf8') } }) },
  }
  apply(ctx, {})
  assert.equal(def.name, 'web_fetch')
  assert.deepEqual(def.parameters.required, ['url'])
  assert.ok(def.parameters.properties.query.description.startsWith('what you need from the page'))
  const value = await def.execute({ url: 'https://colombiavisible.com/x/', query: 'I.R.A. Medellín 1985' }, { signal: new AbortController().signal })
  const [block] = def.output.render({}, value)
  assert.ok(has(block.text, FACTS['I.R.A. Medellín 1985']))
  assert.match(block.text, /\[web_fetch\] https:\/\/colombiavisible\.com\/x\/ — HTTP 200 — secciones omitidas: \d+ de \d+$/)
})

test('errores claros: url invalida, fallo de red y contenido que no es HTML', async () => {
  let def
  const ctx = { effect: (fn) => fn(), tools: { register: (d) => { def = d; return () => {} } }, web: { fetch: async () => { throw new Error('ECONNREFUSED') } } }
  apply(ctx, {})
  await assert.rejects(def.execute({ url: 'ftp://x' }, {}), /url must be an http\(s\) URL/)
  await assert.rejects(def.execute({ url: 'https://x.test/' }, {}), /could not fetch https:\/\/x\.test\/: ECONNREFUSED/)
  ctx.web.fetch = async ({ url }) => ({ url, statusCode: 200, body: { kind: 'binary', content: '' } })
  await assert.rejects(def.execute({ url: 'https://x.test/' }, {}), /returned binary content, not HTML or text/)
})
