import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { changelog, compareVersions, hasUnseen, releasesUpTo } from '../src/changelog.js'

test('versions compare part by part', () => {
  assert.equal(compareVersions('1.10.0', '1.9.3') > 0, true)
  assert.equal(compareVersions('1.6.2', '1.6.2'), 0)
  assert.equal(compareVersions('1.2.0', '1.3') < 0, true)
})

test('the changelog runs newest first and every release has notes', () => {
  for (let i = 1; i < changelog.length; i++) {
    assert.equal(compareVersions(changelog[i - 1].version, changelog[i].version) > 0, true, changelog[i].version)
  }
  for (const release of changelog) {
    assert.ok(release.items.length > 0, release.version)
    assert.ok(release.summary && release.summary.length <= 70, release.version + ' needs a short summary')
  }
})

test('the app lists the same releases as the README version table', () => {
  const readme = readFileSync(new URL('../../README.md', import.meta.url), 'utf8')
  const table = readme.slice(readme.indexOf('## 7. Versions'), readme.indexOf('## 8.'))
  const versions = [...table.matchAll(/^\| (\d+\.\d+\.\d+) \|/gm)].map(match => match[1])
  assert.deepEqual(changelog.map(release => release.version), versions)
})

test('releases newer than the running version stay hidden', () => {
  const shown = releasesUpTo(changelog, '1.6.1').map(release => release.version)
  assert.equal(shown[0], '1.6.1')
  assert.equal(shown.includes('1.6.2'), false)
  assert.equal(releasesUpTo(changelog, null).length, changelog.length)
})

test('the dot shows until the latest release has been opened', () => {
  assert.equal(hasUnseen('1.6.2', null), true)
  assert.equal(hasUnseen('1.6.2', '1.6.1'), true)
  assert.equal(hasUnseen('1.6.2', '1.6.2'), false)
  assert.equal(hasUnseen(undefined, null), false)
})
