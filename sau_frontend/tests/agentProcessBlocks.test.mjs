import test from 'node:test'
import assert from 'node:assert/strict'
import {
  countAgentProcessSteps,
  findAgentProcessBlock,
  formatAgentDuration,
  upsertAgentProcessBlock
} from '../src/utils/agentProcessBlocks.js'

test('keeps process blocks ordered and updates trace state in place', () => {
  const blocks = []
  upsertAgentProcessBlock(blocks, { id: 'skill-2', sequence: 2, type: 'skill', status: 'running', children: [] })
  upsertAgentProcessBlock(blocks, { id: 'block-1', sequence: 1, type: 'text', content: '正在查询' })
  upsertAgentProcessBlock(blocks, { id: 'skill-2', sequence: 2, type: 'skill', status: 'completed', children: [{ id: 'tool-1' }] })

  assert.deepEqual(blocks.map(item => item.id), ['block-1', 'skill-2'])
  assert.equal(findAgentProcessBlock(blocks, 'skill-2').status, 'completed')
  assert.equal(findAgentProcessBlock(blocks, 'skill-2').children.length, 1)
})

test('summarizes completed process steps and elapsed time', () => {
  const blocks = [
    { type: 'text', content: '正在查询' },
    { type: 'skill', children: [{ id: 'tool-1' }, { id: 'tool-2' }] },
    { type: 'skill', children: [] }
  ]

  assert.equal(countAgentProcessSteps(blocks), 3)
  assert.equal(formatAgentDuration(372_000), '6 分钟 12 秒')
  assert.equal(formatAgentDuration(22_000), '22 秒')
  assert.equal(formatAgentDuration(0), '')
})
