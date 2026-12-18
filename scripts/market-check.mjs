// Validate market/index.json with the official DSH parser, and prove the parser still bites.
//
//   npm i --no-save @deepseek-ai/dsh-plugin-market-index && node scripts/market-check.mjs
//
// The index is the install contract for anyone using the plugin market: DSH rejects the *whole* file for
// one bad field, so a typo here silently breaks every install path pointing at this repository.
import { readFileSync, existsSync } from 'node:fs'
import { createRequire } from 'node:module'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const ROOT = path.join(path.dirname(fileURLToPath(import.meta.url)), '..')
const require = createRequire(import.meta.url)

let parseMarketIndex
try {
  ({ parseMarketIndex } = require('@deepseek-ai/dsh-plugin-market-index'))
} catch {
  console.error('missing dependency: run  npm i --no-save @deepseek-ai/dsh-plugin-market-index')
  process.exit(2)
}

const INDEX_URL = 'https://foxsave1015.github.io/bilibili-toolkit/market/index.json'
const file = path.join(ROOT, 'market', 'index.json')
if (!existsSync(file)) { console.error('market/index.json is missing'); process.exit(1) }

const failures = []

let parsed
try {
  parsed = parseMarketIndex(JSON.parse(readFileSync(file, 'utf8')), INDEX_URL)
} catch (error) {
  failures.push(`index rejected: ${error.message}`)
}

// A validator shown only good input proves nothing, so these controls must each be rejected.
const good = { version: '1.0.0', publishTimestamp: 1790000000, source: { type: 'npm' } }
const controls = [
  ['format must be 1', { format: 2, title: 't', plugins: [] }],
  ['a plugin needs at least one version', { format: 1, title: 't', plugins: [{ name: 'a-b' }] }],
  ['a git source needs a full 40-hex commit', { format: 1, title: 't', plugins: [{ name: 'a-b', versions: [{ ...good, source: { type: 'git', url: 'https://x.example/a', commit: 'deadbeef' } }] }] }],
  ['an icon may not point at another host over http', { format: 1, title: 't', plugins: [{ name: 'a-b', icon: 'http://other.example/i.svg', versions: [good] }] }],
  ['localized text keys must be lowercase language ids', { format: 1, title: { EN: 'x' }, plugins: [{ name: 'a-b', versions: [good] }] }],
]
for (const [label, doc] of controls) {
  try { parseMarketIndex(doc, INDEX_URL); failures.push(`control failed: ${label} was accepted`) }
  catch { /* expected */ }
}

if (parsed) {
  let versions = 0
  for (const plugin of parsed.plugins) {
    versions += plugin.versions.length
    for (const version of plugin.versions) {
      if (version.source?.type === 'git' && !/^[0-9a-f]{40}$/.test(version.source.commit ?? '')) {
        failures.push(`${plugin.name}@${version.version}: git commit is not a 40-hex sha`)
      }
      if (!Number.isFinite(version.publishTimestamp) || version.publishTimestamp <= 0) {
        failures.push(`${plugin.name}@${version.version}: publishTimestamp must be a positive Unix seconds value`)
      }
    }
  }
  console.log(`index parsed: ${parsed.plugins.length} plugin(s), ${versions} version(s)`)
}

// The index names the package; the commit it points at must actually carry that name. DSH installs
// git+<url>.git#<commit>, and a commit whose package.json has a different name (this repo was @local/-scoped
// until 2026-12-12) installs something the index does not describe.
if (parsed) {
  for (const plugin of parsed.plugins) {
    for (const version of plugin.versions) {
      if (version.source?.type !== 'git') continue
      const raw = `https://raw.githubusercontent.com/${ownerRepo(version.source.url)}/${version.source.commit}/package.json`
      try {
        const response = await fetch(raw, { signal: AbortSignal.timeout(20_000) })
        if (!response.ok) { failures.push(`${plugin.name}@${version.version}: package.json at the pinned commit returned ${response.status}`); continue }
        const manifest = await response.json()
        if (manifest.name !== plugin.name) failures.push(`${plugin.name}@${version.version}: the pinned commit declares name=${manifest.name}`)
        if (manifest.private) failures.push(`${plugin.name}@${version.version}: the pinned commit is private:true, so it cannot be installed`)
        if (!manifest.dsh?.bundle) failures.push(`${plugin.name}@${version.version}: the pinned commit declares no dsh.bundle`)
      } catch (error) { failures.push(`${plugin.name}@${version.version}: could not read the pinned manifest (${error.message})`) }
    }
  }
}

function ownerRepo (url) {
  const match = String(url).match(/github\.com\/([^/]+)\/([^/.]+)/)
  if (!match) return null
  return `${match[1]}/${match[2]}`
}

if (failures.length) {
  console.log('MARKET INDEX CHECK FAILED')
  for (const failure of failures) console.log(' - ' + failure)
  process.exit(1)
}
console.log(`market index ok: all ${controls.length} negative controls rejected as expected`)
