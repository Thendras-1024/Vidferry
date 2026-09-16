import test from 'node:test'
import assert from 'node:assert/strict'
import { createAgentTypewriter, AGENT_TYPEWRITER_INTERVAL_MS } from '../src/utils/agentTypewriter.js'

test('consumes Unicode deltas in order and calibrates after draining', async () => {
  const timers = []
  const schedule = (callback, delay) => {
    timers.push({ callback, delay, cancelled: false })
    return timers.length - 1
  }
  const cancel = id => { timers[id].cancelled = true }
  const typewriter = createAgentTypewriter({ schedule, cancel })
  const message = { content: '', thinking: true }
  typewriter.enqueue(message, '你🌟好')
  assert.equal(message.isStreaming, true)
  assert.equal(message.isTyping, true)
  assert.equal(timers[0].delay, AGENT_TYPEWRITER_INTERVAL_MS)
  const drained = typewriter.waitForEmpty(message)
  while (timers.some(timer => !timer.cancelled)) {
    const timer = timers.find(item => !item.cancelled && item.callback)
    timer.cancelled = true
    timer.callback()
  }
  await drained
  assert.equal(message.content, '你🌟好')
  typewriter.calibrate(message, '最终答案校准')
  assert.equal(message.content, '最终答案校准')
  assert.equal(message.isStreaming, false)
  assert.equal(message.isTyping, false)
})

test('cancels queued characters immediately', () => {
  const timers = []
  const typewriter = createAgentTypewriter({ schedule: callback => { timers.push(callback); return timers.length - 1 }, cancel: () => {} })
  const message = { content: '' }
  typewriter.enqueue(message, 'abcdef')
  typewriter.cancel(message)
  assert.equal(message.content, '')
  assert.equal(message.isStreaming, false)
  assert.equal(message.isTyping, false)
})
