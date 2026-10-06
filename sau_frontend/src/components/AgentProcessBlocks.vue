<template>
  <div v-if="orderedBlocks.length" class="agent-process-blocks" aria-label="执行过程">
    <template v-for="block in orderedBlocks" :key="block.id">
      <p v-if="block.type === 'text'" class="agent-process-text">
        {{ block.content }}<span v-if="block.isTyping" class="agent-process-caret" aria-hidden="true">▍</span>
      </p>
      <details v-else-if="block.type === 'skill'" class="agent-trace agent-trace-skill" :class="`is-${block.status || 'pending'}`">
        <summary>
          <span class="agent-trace-icon" aria-hidden="true">›_</span>
          <span>{{ traceLabel(block, 'skill') }}</span>
          <span class="agent-trace-chevron" aria-hidden="true">›</span>
        </summary>
        <div class="agent-trace-body">
          <p v-if="block.description" class="agent-trace-description">{{ block.description }}</p>
          <details v-for="tool in block.children || []" :key="tool.id" class="agent-trace agent-trace-tool" :class="`is-${tool.status || 'pending'}`">
            <summary>
              <span class="agent-trace-icon is-tool" aria-hidden="true">›_</span>
              <span>{{ traceLabel(tool, 'tool') }}</span>
              <span class="agent-trace-chevron" aria-hidden="true">›</span>
            </summary>
            <div class="agent-tool-detail">
              <section>
                <strong>调用参数</strong>
                <pre>{{ formatData(tool.input) }}</pre>
                <small v-if="tool.inputTruncated">内容已截断</small>
              </section>
              <section v-if="tool.output !== null && tool.output !== undefined">
                <strong>输出结果</strong>
                <pre>{{ formatData(tool.output) }}</pre>
                <small v-if="tool.outputTruncated">内容已截断</small>
              </section>
              <section v-if="tool.error" class="agent-tool-error">
                <strong>错误</strong>
                <p>{{ tool.error }}</p>
              </section>
              <section>
                <strong>耗时</strong>
                <p>{{ Number(tool.durationMs || 0) }} ms</p>
              </section>
            </div>
          </details>
        </div>
      </details>
    </template>
    <footer v-if="durationLabel" class="agent-process-footer">
      <div v-if="stepCount" class="agent-process-summary"><span aria-hidden="true">✓</span>已完成 {{ stepCount }} 个步骤</div>
      <div class="agent-process-duration">用时 {{ durationLabel }}</div>
    </footer>
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { countAgentProcessSteps, formatAgentDuration } from '@/utils/agentProcessBlocks'

const props = defineProps({
  blocks: { type: Array, default: () => [] },
  durationMs: { type: Number, default: 0 }
})
const orderedBlocks = computed(() => [...props.blocks].sort((a, b) => Number(a.sequence || 0) - Number(b.sequence || 0)))
const stepCount = computed(() => countAgentProcessSteps(props.blocks))
const durationLabel = computed(() => formatAgentDuration(props.durationMs))
const traceLabel = (block, kind) => {
  const fallback = kind === 'skill' ? `${block.name || '未命名'} 技能` : (block.name || '未命名调用')
  const title = String(block.title || fallback).replace(kind === 'skill' ? /^使用\s*/ : /^运行\s*/, '')
  const verbs = kind === 'skill'
    ? { pending: '待使用', running: '正在使用', completed: '已使用', failed: '使用失败' }
    : { pending: '待运行', running: '正在运行', completed: '已运行', failed: '运行失败' }
  return `${verbs[block.status] || verbs.pending} ${title}`
}
const formatData = value => {
  if (typeof value === 'string') return value
  try { return JSON.stringify(value ?? {}, null, 2) } catch { return String(value ?? '') }
}
</script>

<style scoped>
.agent-process-blocks { display: grid; gap: 14px; margin: 2px 0 0; }
.agent-process-text { margin: 0; color: var(--el-text-color-primary); font-size: 14px; line-height: 1.75; white-space: pre-wrap; }
.agent-process-caret { margin-left: 2px; animation: agent-process-blink .9s steps(1, end) infinite; }
.agent-trace { color: var(--el-text-color-placeholder); font-size: 13px; }
.agent-trace > summary { display: grid; grid-template-columns: 17px minmax(0, 1fr) 12px; align-items: center; gap: 7px; width: fit-content; max-width: 100%; min-height: 24px; cursor: pointer; list-style: none; border-radius: 3px; }
.agent-trace > summary::-webkit-details-marker { display: none; }
.agent-trace > summary:focus-visible { outline: 2px solid var(--el-color-primary-light-5); outline-offset: 2px; }
.agent-trace > summary:hover { color: var(--el-text-color-regular); }
.agent-trace-icon { display: grid; place-items: center; width: 14px; height: 14px; border: 1px solid currentColor; border-radius: 4px; font: 8px/1 ui-monospace, SFMono-Regular, Consolas, monospace; }
.agent-trace-icon.is-tool { transform: scale(.9); }
.agent-trace-chevron { text-align: center; transition: transform .16s ease; }
.agent-trace[open] > summary > .agent-trace-chevron { transform: rotate(90deg); }
.agent-trace.is-running > summary > .agent-trace-icon { animation: agent-trace-pulse 1.1s ease-in-out infinite; color: var(--el-color-primary-light-3); }
.agent-trace.is-failed > summary { color: var(--el-color-danger-light-3); }
.agent-trace-body { display: grid; gap: 7px; margin: 5px 0 0 24px; }
.agent-trace-description { margin: 2px 0 4px; color: var(--el-text-color-placeholder); font-size: 12px; line-height: 1.5; }
.agent-trace-tool { padding-left: 1px; }
.agent-tool-detail { display: grid; gap: 9px; margin: 5px 0 8px 22px; padding: 7px 10px; border-left: 1px solid var(--el-border-color-lighter); }
.agent-tool-detail section { min-width: 0; }
.agent-tool-detail strong { display: block; margin-bottom: 4px; color: var(--el-text-color-secondary); font-size: 11px; font-weight: 600; }
.agent-tool-detail p { margin: 0; line-height: 1.5; }
.agent-tool-detail pre { max-height: 240px; margin: 0; overflow: auto; color: var(--el-text-color-regular); font: 11px/1.55 ui-monospace, SFMono-Regular, Consolas, monospace; white-space: pre-wrap; overflow-wrap: anywhere; }
.agent-tool-error p { color: var(--el-color-danger); }
.agent-process-footer { display: grid; gap: 12px; margin-top: 2px; color: var(--el-text-color-placeholder); font-size: 13px; }
.agent-process-footer::after { content: ''; display: block; height: 1px; background: var(--el-border-color-lighter); }
.agent-process-summary { display: flex; align-items: center; gap: 7px; }
.agent-process-summary > span { display: grid; place-items: center; width: 15px; height: 15px; border: 1px solid currentColor; border-radius: 50%; font-size: 9px; }
.agent-process-duration { font-size: 12px; }
@keyframes agent-process-blink { 50% { opacity: 0; } }
@keyframes agent-trace-pulse { 50% { opacity: .35; } }
@media (max-width: 680px) { .agent-trace-body, .agent-tool-detail { margin-left: 12px; } .agent-tool-detail { padding-right: 6px; } }
@media (prefers-reduced-motion: reduce) { .agent-process-caret, .agent-trace.is-running > summary > .agent-trace-icon { animation: none; } .agent-trace-chevron { transition: none; } }
</style>
