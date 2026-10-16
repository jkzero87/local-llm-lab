// web_fetch con foco en paginas de lista, con las 6 llamadas reales del modelo (sesiones 6ead7921 y 60623d02 del
// 2026-10-16, consultas copiadas tal cual). Antes de este cambio BM25 devolvia "MÁS SOBRE: ...", "Siga leyendo:" y
// titulos, y el modelo escribio "Kraken — Bucaramanga".
// Run: node --test test/web-fetch-focus-lists.test.mjs   (PAGES_DIR overrides ~/dsh-compare/focus_fetch/pages)
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { homedir } from 'node:os'
import { join } from 'node:path'
import { cleanBlocks, focusText, isJunkSection, sectionsOf } from '../lib/web-fetch-focus.mjs'

const PAGES = process.env.PAGES_DIR ?? join(homedir(), 'dsh-compare/focus_fetch/pages')
const CALLS = [
  { session: '6ead7921', step: 2, page: 'colombiavisible.html', query: 'lista de las 10 bandas esenciales del rock colombiano, orden, año de formación, ciudad' },
  { session: '6ead7921', step: 2, page: 'diariolalibertad.html', query: 'lista de las 10 bandas del rock colombiano, orden, años, álbumes' },
  { session: '60623d02', step: 2, page: 'radioacktiva.html', query: 'mejor banda de rock en la historia de Colombia Billboard listado nombres' },
  { session: '60623d02', step: 2, page: 'colombiavisible.html', query: '10 bandas esenciales historia rock colombiano lista nombres ciudad año' },
  { session: '60623d02', step: 2, page: 'diariolalibertad.html', query: '10 bandas que marcaron historia rock colombiano lista nombres' },
  { session: '60623d02', step: 3, page: 'colombiavisible.html', query: 'nombres de las 10 bandas esenciales rock colombiano lista completa Aterciopelados Kraken La Nueva Banda La Pestilencia Compañía Ilimitada 1280 Almas' },
]
// City/year sentences the saved pages contain for the bands the app named (Aterciopelados, Kraken, La Pestilencia,
// Compañía Ilimitada, La Nueva Banda — the page says "La Banda Nueva" —, The Speakers). diariolalibertad and
// radioacktiva give no city or year for these bands, so they expect none.
const FACTS = {
  'colombiavisible.html': ['un dúo se gestaba en Bogotá', 'esta banda oriunda de Medellín', 'Formada en Bogotá hacia el año 1986',
    'Compañía Ilimitada (1973)', 'La Banda Nueva (1972)', 'The Speakers (1965)', 'Aterciopelados (1990)', 'Kraken (1984)'],
  'diariolalibertad.html': [],
  'radioacktiva.html': [],
}

for (const call of CALLS) {
  test(`${call.session} paso ${call.step} · ${call.page}`, () => {
    const sections = sectionsOf(cleanBlocks(readFileSync(join(PAGES, call.page), 'utf8')))
    const { text, mode } = focusText(sections, call.query)
    for (const fact of FACTS[call.page]) assert.ok(text.includes(fact), `falta "${fact}" (modo ${mode})`)
    assert.ok(!/MÁS SOBRE|Siga leyendo/.test(text), 'devolvio la caja de etiquetas o "Siga leyendo"')
    assert.ok(text.length / 4 <= 1600, `${Math.ceil(text.length / 4)} tokens (chars/4) > 1600`)
  })
}

test('colombiavisible con consulta de lista entra en modo hojear', () => {
  const sections = sectionsOf(cleanBlocks(readFileSync(join(PAGES, 'colombiavisible.html'), 'utf8')))
  assert.equal(focusText(sections, CALLS[3].query).mode, 'skim')
})

test('Wikipedia (muchos h2, sin señal de lista) sigue en foco BM25 y trae el número de presidente', () => {
  const sections = sectionsOf(cleanBlocks(readFileSync(join(PAGES, 'wikipedia_espriella.html'), 'utf8')))
  const { text, mode } = focusText(sections, 'número de presidente de Colombia')
  assert.equal(mode, 'focus')
  assert.match(text, /43\.\s?º presidente/)
})

test('filtro de basura: caja de etiquetas, "Siga leyendo" y listas de nombres; la prosa se queda', () => {
  assert.ok(isJunkSection({ heading: 'MÁS SOBRE: 1280 Almas • Aterciopelados • Kraken • La Pestilencia • Rock', body: '' }))
  assert.ok(isJunkSection({ heading: 'Siga leyendo:', body: 'Algo' }))
  assert.ok(isJunkSection({ heading: 'Etiquetas', body: 'rock, Colombia' }))
  assert.ok(isJunkSection({ heading: '', body: 'Kraken, Aterciopelados, La Pestilencia, 1280 Almas, Superlitio, Masacre' }))
  assert.ok(!isJunkSection({ heading: 'La Pestilencia (1986)', body: 'Formada en Bogotá hacia el año 1986, desde la percepción de los expertos es una de las bandas que más coherencia ha tenido. Los sonidos de la banda están influenciados por el hardcore.' }))
})
