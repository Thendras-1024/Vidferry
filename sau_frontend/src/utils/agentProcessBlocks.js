export const upsertAgentProcessBlock = (blocks, block) => {
  if (!Array.isArray(blocks) || !block?.id) return null
  const index = blocks.findIndex(item => item.id === block.id)
  if (index >= 0) blocks.splice(index, 1, block)
  else blocks.push(block)
  blocks.sort((a, b) => Number(a.sequence || 0) - Number(b.sequence || 0))
  return block
}

export const findAgentProcessBlock = (blocks, id) => (blocks || []).find(block => block.id === id) || null

export const countAgentProcessSteps = blocks => (blocks || []).reduce((total, block) => (
  total + (block?.type === 'skill' ? Math.max(1, (block.children || []).length) : 0)
), 0)

export const formatAgentDuration = durationMs => {
  const totalSeconds = Math.max(0, Math.round(Number(durationMs || 0) / 1000))
  if (!totalSeconds) return ''
  const minutes = Math.floor(totalSeconds / 60)
  const seconds = totalSeconds % 60
  return minutes ? `${minutes} 分钟${seconds ? ` ${seconds} 秒` : ''}` : `${seconds} 秒`
}
