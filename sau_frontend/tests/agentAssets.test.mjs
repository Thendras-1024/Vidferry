import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { resolveAgentAssetUrl } from '../src/utils/agentAssets.js'

test('resolves agent asset paths through the configured API base', () => {
  assert.equal(
    resolveAgentAssetUrl('/agents/videos/video-1/thumbnail?sessionId=session-1', '/api'),
    '/api/agents/videos/video-1/thumbnail?sessionId=session-1'
  )
  assert.equal(
    resolveAgentAssetUrl('/agents/videos/video-1/thumbnail', 'https://api.example.test/'),
    'https://api.example.test/agents/videos/video-1/thumbnail'
  )
})

test('leaves already resolved and external asset URLs unchanged', () => {
  for (const url of [
    '/api/agents/videos/video-1/thumbnail',
    'https://i.ytimg.com/vi/video-1/hqdefault.jpg',
    'data:image/png;base64,abc',
    'blob:https://example.test/id'
  ]) {
    assert.equal(resolveAgentAssetUrl(url, '/api'), url)
  }
})

test('video lists replace image load failures with a neutral placeholder', () => {
  for (const relativePath of [
    '../src/components/AgentVideoStatusCard.vue',
    '../src/components/AgentVideoSelectionTray.vue'
  ]) {
    const source = readFileSync(fileURLToPath(new URL(relativePath, import.meta.url)), 'utf8')
    assert.match(source, /<template #error>/)
    assert.match(source, /暂无封面/)
  }
})
