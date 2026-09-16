export const AGENT_TYPEWRITER_INTERVAL_MS = 16

export function createAgentTypewriter({
  interval = AGENT_TYPEWRITER_INTERVAL_MS,
  schedule = (callback, delay) => setTimeout(callback, delay),
  cancel = timer => clearTimeout(timer)
} = {}) {
  const states = new WeakMap()

  const getState = message => {
    let state = states.get(message)
    if (!state) {
      state = { queue: [], timer: null, waiters: [] }
      states.set(message, state)
    }
    return state
  }

  const resolveWaiters = state => {
    const waiters = state.waiters.splice(0)
    waiters.forEach(resolve => resolve())
  }

  const pump = message => {
    const state = states.get(message)
    if (!state) return
    state.timer = null
    if (state.queue.length) {
      message.content += state.queue.shift()
      state.timer = schedule(() => pump(message), interval)
    } else {
      message.isTyping = false
      resolveWaiters(state)
    }
  }

  const enqueue = (message, content) => {
    if (!message || !content) return
    const state = getState(message)
    state.queue.push(...Array.from(String(content)))
    message.thinking = false
    message.isStreaming = true
    message.isTyping = true
    if (state.timer === null) state.timer = schedule(() => pump(message), interval)
  }

  const waitForEmpty = message => {
    const state = states.get(message)
    if (!state || (!state.queue.length && state.timer === null)) return Promise.resolve()
    return new Promise(resolve => state.waiters.push(resolve))
  }

  const stop = message => {
    const state = states.get(message)
    if (state?.timer !== null) cancel(state.timer)
    if (state) {
      state.timer = null
      state.queue = []
      resolveWaiters(state)
    }
    message.isStreaming = false
    message.isTyping = false
    states.delete(message)
  }

  const cancelPending = message => stop(message)

  const calibrate = (message, answer) => {
    message.content = String(answer ?? message.content ?? '')
    stop(message)
  }

  return { enqueue, waitForEmpty, stop, cancel: cancelPending, calibrate }
}
