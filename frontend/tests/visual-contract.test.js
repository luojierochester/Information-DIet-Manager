import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, readdirSync } from 'node:fs'
import { parse, compileStyle } from '@vue/compiler-sfc'

// Spatial Liquid Glass Architecture Contract:
// Verifies modular component decomposition, valid SFC/CSS compilation,
// optical glass rim & cursor spotlight rules, asymmetric 12-column Bento layout,
// Spotlight (Ctrl+K) command palette, 4-tab Preferences sheet, and right-side drawer.

function loadSfc(relPath) {
  const fileUrl = new URL(relPath, import.meta.url)
  const source = readFileSync(fileUrl, 'utf8')
  const { descriptor, errors } = parse(source, { filename: relPath })
  assert.deepEqual(errors, [], `${relPath} must parse without Vue SFC errors`)
  const cssSource = descriptor.styles.map(s => s.content).join('\n')
  if (cssSource.trim()) {
    const compiled = compileStyle({ source: cssSource, filename: relPath, id: 'contract', scoped: false })
    assert.deepEqual(compiled.errors, [], `${relPath} styles must compile cleanly`)
  }
  return { source, descriptor }
}

const elements = node => (node?.children || []).filter(child => child.type === 1)
const walk = node => [node, ...elements(node).flatMap(walk)]
const attr = (node, name) => node.props?.find(prop => prop.type === 6 && prop.name === name)?.value?.content
const hasClass = (node, value) => (attr(node, 'class') || '').split(/\s+/).includes(value)

test('all modular Spatial Liquid Glass SFCs and optical stylesheets compile cleanly', () => {
  const glassCss = readFileSync(new URL('../src/styles/liquid-glass.css', import.meta.url), 'utf8')
  const compiledGlass = compileStyle({ source: glassCss, filename: 'liquid-glass.css', id: 'glass', scoped: false })
  assert.deepEqual(compiledGlass.errors, [])
  assert.ok(glassCss.includes('backdrop-filter: blur(28px) saturate(185%)'), 'Specular frosted glass blur required')
  assert.ok(glassCss.includes('mask-composite: exclude'), 'Diagonal 1px refractive bevel rim required')
  assert.ok(glassCss.includes('--spot-x') && glassCss.includes('--spot-y'), 'Cursor-reactive spotlight tokens required')
  assert.ok(glassCss.includes('prefers-reduced-motion: reduce'), 'Reduced motion accessibility guard required')
  assert.ok(glassCss.includes('prefers-contrast: more'), 'Increased contrast accessibility guard required')
  assert.ok(glassCss.includes('SelectedItem') && glassCss.includes('SelectedItemText'), 'Forced-colors active controls must use SelectedItem/SelectedItemText')
  assert.ok(glassCss.includes('.eq-fill') && glassCss.includes('.eq-jade-core'), 'Forced-colors equalizer bars must retain visible fills')
  assert.ok(glassCss.includes('html.light-mode'), 'Opaque html/body root background must match light theme')

  for (const sfc of [
    '../src/App.vue',
    '../src/components/AmbientParticleField.vue',
    '../src/components/CognitiveMetabolismStudio.vue',
    '../src/components/DietNarrativeReceipt.vue',
    '../src/components/SpotlightModal.vue',
    '../src/components/PreferencesModal.vue',
    '../src/components/RecordsDrawer.vue',
  ]) {
    loadSfc(sfc)
  }
})

test('App.vue orchestrates AmbientParticleField, topbar, Hero strip, and asymmetric 12-col Bento grid', () => {
  const { source, descriptor } = loadSfc('../src/App.vue')
  const root = elements(descriptor.template.ast)[0]
  assert.ok(hasClass(root, 'spatial-shell') && hasClass(root, 'dashboard-container'))

  const allNodes = walk(root)
  assert.ok(allNodes.some(n => n.tag === 'AmbientParticleField'), 'Data-reactive ambient particle canvas must be mounted')
  assert.ok(allNodes.some(n => n.tag === 'DietNarrativeReceipt'), 'Narrative diet receipt must be mounted')
  assert.ok(allNodes.some(n => n.tag === 'SpotlightModal'), 'Ctrl+K Spotlight command palette must be mounted')
  assert.ok(allNodes.some(n => n.tag === 'PreferencesModal'), 'Segmented preferences modal must be mounted')
  assert.ok(allNodes.some(n => n.tag === 'RecordsDrawer'), 'Right-side reading trace drawer must be mounted')

  const grid = allNodes.find(n => hasClass(n, 'bento-grid'))
  assert.ok(grid && grid.tag === 'main', 'Main analytics viewport must use Bento grid')
  const cards = elements(grid)
  assert.equal(cards.length, 4, 'Bento grid renders the four core analytics cards')
  assert.ok(hasClass(cards[0], 'bento-span-5') && hasClass(cards[1], 'bento-span-7'), 'Top Bento row uses asymmetric 5:7 proportion')
  assert.ok(hasClass(cards[2], 'bento-span-6') && hasClass(cards[3], 'bento-span-6'), 'Bottom Bento row uses balanced 6:6 proportion')
  assert.ok(source.includes('grid-template-columns: repeat(12, minmax(0, 1fr))'))
})

test('SpotlightModal and PreferencesModal cleanly separate search/discovery from 4-tab system management', () => {
  const spotlight = loadSfc('../src/components/SpotlightModal.vue')
  const spotlightIds = walk(spotlight.descriptor.template.ast).map(n => attr(n, 'data-testid')).filter(Boolean)
  for (const id of ['records-query', 'search-mode', 'records-source', 'apply-filter', 'clear-filter', 'find-similar']) {
    assert.ok(spotlightIds.includes(id), `SpotlightModal must own ${id}`)
  }

  const prefs = loadSfc('../src/components/PreferencesModal.vue')
  assert.ok(prefs.source.includes("'connection'") && prefs.source.includes("'appearance'") && prefs.source.includes("'engine'") && prefs.source.includes("'vault'"))
  const prefIds = walk(prefs.descriptor.template.ast).map(n => attr(n, 'data-testid')).filter(Boolean)
  for (const id of [
    'admin-key', 'connect', 'disconnect', 'check-health', 'check-pairings',
    'theme-toggle', 'ambient-toggle',
    'analysis-days', 'analysis-timezone', 'analysis-cache-mode', 'run-summary', 'run-attention', 'load-history', 'check-inference', 'reindex-embeddings',
    'import-file', 'import-submit', 'export-view', 'export-format', 'export-download',
    'backup-scope', 'restore-mode', 'backup', 'restore-file', 'restore', 'delete-record-id', 'delete-record', 'delete-all',
  ]) {
    assert.ok(prefIds.includes(id), `PreferencesModal must own ${id}`)
  }
})

test('RecordsDrawer stays fixed on the right with smooth slide/fade transitions and no deletion controls', () => {
  const drawer = loadSfc('../src/components/RecordsDrawer.vue')
  const nodes = walk(drawer.descriptor.template.ast)
  assert.ok(nodes.some(n => hasClass(n, 'drawer-panel')))
  assert.ok(nodes.some(n => hasClass(n, 'drawer-overlay')))
  assert.equal(nodes.some(n => attr(n, 'data-testid') === 'delete-record'), false, 'Drawer must remain read-only')
  assert.ok(drawer.source.includes('position: fixed') && drawer.source.includes('right: 0'))
})

test('scoped <style> :global() selectors never truncate trailing descendants to bare .spatial-shell root rules', () => {
  const componentFiles = readdirSync(new URL('../src/components', import.meta.url))
    .filter(name => name.endsWith('.vue'))
    .map(name => `../src/components/${name}`)
  const allSfcs = ['../src/App.vue', ...componentFiles]

  for (const relPath of allSfcs) {
    const { descriptor } = loadSfc(relPath)
    for (const styleBlock of descriptor.styles) {
      if (!styleBlock.scoped) continue
      const source = styleBlock.content
      // Vue 3 scoped CSS drops trailing descendants after :global(A) B -> bare A
      assert.equal(
        /:global\([^)]+\)\s+[^\s{,]/.test(source),
        false,
        `${relPath} must wrap full descendant selectors inside :global(...) instead of ":global(A) B"`
      )
      const compiled = compileStyle({
        source,
        filename: relPath,
        id: 'data-v-contract',
        scoped: true,
      })
      assert.deepEqual(compiled.errors, [], `${relPath} scoped CSS must compile cleanly`)
      assert.equal(
        /(?:^|[},;\s])\.spatial-shell(?:\.light-mode|\[data-density=[^\]]+\])\s*\{/.test(compiled.code),
        false,
        `${relPath} scoped CSS must not compile to a bare .spatial-shell root rule`
      )
    }
  }
})

test('Round 23 Apple-Craft contract: >=12px typography floor, overflow-x: clip sticky header, and zero XSS sinks', () => {
  const glassCss = readFileSync(new URL('../src/styles/liquid-glass.css', import.meta.url), 'utf8')
  const shellRule = /\.spatial-shell\s*\{[^}]*\}/.exec(glassCss)
  assert.ok(shellRule, '.spatial-shell rule must exist in liquid-glass.css')
  assert.ok(shellRule[0].includes('overflow-x: clip'), '.spatial-shell must use overflow-x: clip so sticky topbar works')
  assert.equal(shellRule[0].includes('overflow-x: hidden'), false, '.spatial-shell must not use overflow-x: hidden')
  for (const token of ['--type-hero-num:', '--type-title:', '--type-body:', '--type-control:', '--type-secondary:', '--type-caption: 0.75rem']) {
    assert.ok(glassCss.includes(token), `liquid-glass.css must define ${token}`)
  }

  const styleFiles = readdirSync(new URL('../src/styles', import.meta.url))
    .filter(n => n.endsWith('.css'))
    .map(n => `../src/styles/${n}`)
  const componentFiles = readdirSync(new URL('../src/components', import.meta.url))
    .filter(n => n.endsWith('.vue'))
    .map(n => `../src/components/${n}`)
  const composableFiles = readdirSync(new URL('../src/composables', import.meta.url))
    .filter(n => n.endsWith('.js'))
    .map(n => `../src/composables/${n}`)

  // 1. Strict >= 12px / >= 0.75rem CSS typography floor across all stylesheets & Vue SFCs
  for (const relPath of ['../src/style.css', '../src/App.vue', ...styleFiles, ...componentFiles]) {
    const src = readFileSync(new URL(relPath, import.meta.url), 'utf8')
    for (const match of src.matchAll(/font-size\s*:\s*([0-9.]+)(px|rem)\b/g)) {
      const value = Number(match[1])
      const unit = match[2]
      if (unit === 'px') assert.ok(value >= 12, `${relPath} has sub-12px font-size: ${match[0]}`)
      if (unit === 'rem') assert.ok(value >= 0.75, `${relPath} has sub-0.75rem font-size: ${match[0]}`)
    }
  }

  // 2. Strict >= 12px ECharts fontSize floor and Canvas ctx.font floor
  const chartsSrc = readFileSync(new URL('../src/cyber-charts.js', import.meta.url), 'utf8')
  for (const match of chartsSrc.matchAll(/fontSize\s*:\s*([0-9.]+)/g)) {
    assert.ok(Number(match[1]) >= 12, `cyber-charts.js has sub-12px fontSize: ${match[0]}`)
  }
  const receiptSrc = readFileSync(new URL('../src/components/DietNarrativeReceipt.vue', import.meta.url), 'utf8')
  for (const match of receiptSrc.matchAll(/ctx\.font\s*=[^\n]*?(\d+(?:\.\d+)?)px/g)) {
    assert.ok(Number(match[1]) >= 12, `DietNarrativeReceipt Canvas ctx.font below 12px: ${match[0]}`)
  }

  // 3. Zero XSS sink patterns across all frontend source files
  const allSrc = [
    '../src/App.vue',
    '../src/cyber-charts.js',
    '../src/dashboard-data.js',
    '../src/local-api.js',
    '../src/i18n/messages.js',
    ...componentFiles,
    ...composableFiles,
  ]
  for (const relPath of allSrc) {
    const src = readFileSync(new URL(relPath, import.meta.url), 'utf8')
    assert.equal(/\bv-html\b|\binnerHTML\b|\bouterHTML\b|\binsertAdjacentHTML\b|\beval\s*\(/.test(src), false, `${relPath} must contain zero XSS/eval sinks`)
  }
})
