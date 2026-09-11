<template>
  <el-dialog v-model="dialogVisible" class="task-flow-dialog" width="min(1240px, calc(100vw - 28px))" append-to-body destroy-on-close>
    <template #header>
      <div class="flow-dialog-heading">
        <div class="flow-dialog-title">
          <strong :title="chineseTitle">{{ chineseTitle }}</strong>
          <small class="flow-dialog-english" :title="englishTitle">{{ englishTitle }}</small>
          <span>{{ detail?.task?.typeLabel }} · {{ detail?.task?.statusLabel }}</span>
        </div>
        <div class="flow-dialog-summary">
          <span class="flow-dialog-progress">{{ detail?.task?.progress || 0 }}%</span>
          <span>开始 {{ formatTime(detail?.task?.startedAt) }}</span>
          <span>{{ detail?.task?.finishedAt ? `完成 ${formatTime(detail.task.finishedAt)}` : '进行中' }}</span>
          <span>总耗时 {{ taskDuration }}</span>
        </div>
      </div>
    </template>

    <div v-if="detail?.downloadOnly" class="download-task-summary">
      <div class="download-summary-mark" :class="`is-${detail.task.status}`">!</div>
      <div><strong>下载任务{{ detail.task.statusLabel }}</strong><p>{{ detail.message }}</p><small>下载任务不进入处理流程图。</small></div>
    </div>

    <template v-else-if="detail?.graph">
      <div class="flow-legend" aria-label="流程状态图例">
        <span v-for="item in statusLegend" :key="item.status" class="flow-legend-item">
          <i class="flow-legend-dot" :class="`legend-${item.status}`" />
          {{ item.label }}
        </span>
      </div>
      <div class="task-flow-scroll">
        <div class="task-flow-canvas" :style="canvasStyle">
          <div
            v-for="(lane, index) in detail.graph.lanes"
            :key="lane.id"
            class="flow-lane-band"
            :class="{ 'is-even': index % 2 === 0 }"
            :style="laneStyle(index)"
          >
            <span class="flow-lane-label">{{ lane.label }}</span>
          </div>
          <svg class="task-flow-edges" :width="canvasWidth" :height="canvasHeight" aria-hidden="true">
            <defs>
              <marker
                v-for="status in markerStatuses"
                :id="`flow-arrow-${status}`"
                :key="status"
                markerWidth="8"
                markerHeight="8"
                refX="7"
                refY="4"
                orient="auto"
                markerUnits="strokeWidth"
              >
                <path d="M 0 0 L 8 4 L 0 8 z" :class="`arrow-${status}`" />
              </marker>
            </defs>
            <g v-for="(edge, index) in detail.graph.edges" :key="`${edge.from}-${edge.to}`" :class="edgeClasses(edge)">
              <path class="flow-edge-underlay" :d="edgePath(edge, index)" />
              <path
                class="flow-edge"
                :d="edgePath(edge, index)"
                :marker-end="`url(#flow-arrow-${markerStatus(edge.status)})`"
              />
              <text v-if="edge.label" class="flow-edge-label" :x="edgeLabelPosition(edge, index).x" :y="edgeLabelPosition(edge, index).y">{{ edge.label }}</text>
            </g>
          </svg>
          <el-tooltip v-for="node in detail.graph.nodes" :key="node.id" placement="top" effect="light">
            <template #content>
              <div class="dependency-tooltip">
                <strong>时间</strong>
                <span>开始：{{ formatTime(node.startedAt) }}</span>
                <span>结束：{{ formatTime(node.endedAt) }}</span>
                <template v-if="node.dependencySummary">
                  <strong>依赖状态</strong>
                  <span v-if="node.dependencySummary.completed.length">已完成：{{ node.dependencySummary.completed.join('、') }}</span>
                  <span v-if="node.dependencySummary.reused.length">已复用：{{ node.dependencySummary.reused.join('、') }}</span>
                  <span v-if="node.dependencySummary.running.length">进行中：{{ node.dependencySummary.running.join('、') }}</span>
                  <span v-if="node.dependencySummary.pending.length">未开始：{{ node.dependencySummary.pending.join('、') }}</span>
                  <span v-if="node.dependencySummary.blocked.length">异常阻塞：{{ node.dependencySummary.blocked.join('、') }}</span>
                </template>
              </div>
            </template>
            <button
              class="flow-node"
              :class="[`node-${node.status}`, { 'node-synthetic': node.synthetic }]"
              :style="nodeStyle(node)"
              :aria-label="`${node.label} ${node.statusLabel}`"
              :title="node.label"
              @click="selectedNode = node"
            >
              <span class="flow-node-status" aria-hidden="true" />
              <strong>{{ node.label }}</strong>
              <small>{{ node.statusLabel }}</small>
              <small class="flow-node-duration">{{ nodeDuration(node) }}</small>
              <span v-if="node.fallbackReason || node.errorReason" class="flow-node-alert" aria-hidden="true">!</span>
            </button>
          </el-tooltip>
        </div>
      </div>
    </template>

    <section v-if="selectedNode" class="flow-node-detail" aria-live="polite">
      <div class="flow-node-detail-title">
        <div class="flow-detail-heading">
          <span class="flow-detail-kicker">阶段详情</span>
          <strong>{{ selectedNode.label }}</strong>
        </div>
        <el-tag size="small" :type="tagType(selectedNode.status)">{{ selectedNode.statusLabel }}</el-tag>
      </div>
      <div v-if="selectedNode.message" class="flow-detail-message">{{ selectedNode.message }}</div>
      <div v-if="selectedNode.fallbackReason || selectedNode.errorReason" class="flow-detail-notices">
        <p v-if="selectedNode.fallbackReason" class="flow-warning"><span>降级原因</span>{{ selectedNode.fallbackReason }}</p>
        <p v-if="selectedNode.errorReason" class="flow-error"><span>异常原因</span>{{ selectedNode.errorReason }}</p>
      </div>
      <div class="flow-node-detail-grid">
        <span>开始时间</span><b>{{ selectedNode.startedAt || '未开始' }}</b>
        <span>结束时间</span><b>{{ selectedNode.endedAt || '进行中' }}</b>
        <span>耗时</span><b>{{ duration(selectedNode.durationSeconds) }}</b>
      </div>
      <div v-if="dependencyGroups(selectedNode).length" class="flow-dependency-list">
        <span class="flow-detail-label">依赖状态</span>
        <div class="flow-dependency-groups">
          <span v-for="group in dependencyGroups(selectedNode)" :key="group.label" class="flow-dependency-group">
            <b>{{ group.label }}</b>{{ group.values.join('、') }}
          </span>
        </div>
      </div>
      <p v-if="selectedNode.inferred" class="flow-inferred">依赖关系由阶段规则推导</p>
    </section>
    <el-empty v-else-if="!detail" description="暂无任务详情" />
  </el-dialog>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import { backendTimeMs, formatBeijingTime } from '@/utils/time'

const props = defineProps({ visible: Boolean, detail: { type: Object, default: null } })
const emit = defineEmits(['update:visible'])
const dialogVisible = computed({ get: () => props.visible, set: value => emit('update:visible', value) })
const selectedNode = ref(null)
const chineseTitle = computed(() => props.detail?.task?.chineseTitle || '原题中文翻译未生成')
const englishTitle = computed(() => props.detail?.task?.englishTitle || props.detail?.task?.title || '')
const laneIndexes = computed(() => Object.fromEntries((props.detail?.graph?.lanes || []).map((lane, index) => [lane.id, index])))
const statusLegend = [
  { status: 'success', label: '已完成' },
  { status: 'running', label: '进行中' },
  { status: 'warning', label: '已降级继续' },
  { status: 'failed', label: '失败 / 异常' },
  { status: 'pending', label: '未开始' },
  { status: 'reused', label: '已复用' },
]
const markerStatuses = ['success', 'running', 'warning', 'failed', 'reused', 'pending']
const laneTop = 42
const laneHeight = 94
const laneLabelWidth = 116
const columnWidth = 154
const nodeWidth = 128
const nodeHeight = 68
const visualColumn = node => Number(node.column || 0) + (node.id === 'highlight' && (props.detail?.graph?.nodes || []).some(item => item.id === 'cover') ? 1 : 0)
const maxColumn = computed(() => Math.max(1, ...(props.detail?.graph?.nodes || []).map(visualColumn)))
const canvasWidth = computed(() => laneLabelWidth + (maxColumn.value + 1) * columnWidth + 68)
const canvasHeight = computed(() => Math.max(250, laneTop + (props.detail?.graph?.lanes?.length || 1) * laneHeight + 10))
const canvasStyle = computed(() => ({ width: `${canvasWidth.value}px`, height: `${canvasHeight.value}px` }))
const taskDuration = computed(() => durationBetween(props.detail?.task?.startedAt, props.detail?.task?.finishedAt))

watch(() => props.detail, () => { selectedNode.value = null })

const laneStyle = index => ({ top: `${laneTop + index * laneHeight}px`, height: `${laneHeight}px` })
const nodeStyle = node => ({
  left: `${laneLabelWidth + visualColumn(node) * columnWidth + 12}px`,
  top: `${laneTop + (laneIndexes.value[node.laneId] || 0) * laneHeight + 13}px`,
})
const nodeById = id => (props.detail?.graph?.nodes || []).find(node => node.id === id)
const edgeCoordinates = edge => {
  const from = nodeById(edge.from)
  const to = nodeById(edge.to)
  if (!from || !to) return null
  const fromX = laneLabelWidth + visualColumn(from) * columnWidth + 12 + nodeWidth
  const toX = laneLabelWidth + visualColumn(to) * columnWidth + 12
  const fromY = laneTop + (laneIndexes.value[from.laneId] || 0) * laneHeight + 13 + nodeHeight / 2
  const toY = laneTop + (laneIndexes.value[to.laneId] || 0) * laneHeight + 13 + nodeHeight / 2
  return { fromX, toX, fromY, toY }
}
const edgeRouteX = coords => {
  const midpoint = (coords.fromX + coords.toX) / 2
  return Math.min(coords.toX - 18, Math.max(coords.fromX + 18, midpoint))
}
const edgePath = edge => {
  const coords = edgeCoordinates(edge)
  if (!coords) return ''
  const routeX = edgeRouteX(coords)
  return `M ${coords.fromX} ${coords.fromY} H ${routeX} V ${coords.toY} H ${coords.toX}`
}
const edgeLabelPosition = edge => {
  const coords = edgeCoordinates(edge)
  if (!coords) return { x: 0, y: 0 }
  const routeX = edgeRouteX(coords)
  return {
    x: coords.fromY === coords.toY ? (coords.fromX + coords.toX) / 2 : routeX,
    y: coords.fromY === coords.toY ? coords.fromY - 9 : (coords.fromY + coords.toY) / 2 - 6,
  }
}
const markerStatus = status => markerStatuses.includes(status) ? status : 'pending'
const edgeClasses = edge => [`edge-${markerStatus(edge.status)}`, `edge-kind-${edge.kind || 'serial'}`]
const dependencyGroups = node => {
  const summary = node?.dependencySummary || {}
  return [
    { label: '已完成', values: summary.completed || [] },
    { label: '已复用', values: summary.reused || [] },
    { label: '进行中', values: summary.running || [] },
    { label: '未开始', values: summary.pending || [] },
    { label: '异常阻塞', values: summary.blocked || [] },
  ].filter(group => group.values.length)
}
const tagType = status => ({ success: 'success', confirmed: 'success', reused: 'info', partial: 'warning', uncertain: 'warning', needs_verification: 'warning', waiting_existing: 'warning', cancelled: 'info', failed: 'danger', abnormal: 'danger', warning: 'warning', running: '', waiting: 'warning' }[status] || 'info')
const formatTime = value => {
  if (!value) return '未记录'
  return formatBeijingTime(value, { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit', second: '2-digit' }) || '未记录'
}
const duration = seconds => `${Math.max(0, Math.round(Number(seconds) || 0))} 秒`
const taskDurationText = seconds => {
  const total = Math.max(0, Math.round(Number(seconds) || 0))
  return `${Math.floor(total / 3600)}时${Math.floor(total % 3600 / 60)}分${total % 60}秒`
}
const durationBetween = (startedAt, endedAt) => {
  if (!startedAt) return '—'
  const started = backendTimeMs(startedAt)
  const ended = endedAt ? backendTimeMs(endedAt) : Date.now()
  return Number.isNaN(started) || Number.isNaN(ended) ? '—' : taskDurationText((ended - started) / 1000)
}
const nodeDuration = node => node.status === 'pending' || node.status === 'waiting' || !node.startedAt ? '—' : node.status === 'running' && !node.endedAt ? '进行中' : duration(node.durationSeconds)
</script>

<style scoped lang="scss">
@use '@/styles/variables.scss' as *;

.flow-dialog-heading { display: flex; gap: 18px; align-items: center; padding-right: 20px; }
.flow-dialog-title { min-width: 0; flex: 1; }
.flow-dialog-title strong, .flow-dialog-english { display: block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.flow-dialog-title strong { color: $text-primary; font-size: 16px; }
.flow-dialog-english { margin-top: 3px; color: $text-secondary !important; font-size: 11px !important; }
.flow-dialog-title > span { display: block; margin-top: 3px; color: $text-secondary; font-size: 12px; }
.flow-dialog-summary { display: grid; flex: 0 0 auto; grid-template-columns: auto auto; column-gap: 10px; align-items: center; color: $text-secondary; font-size: 11px; font-variant-numeric: tabular-nums; }
.flow-dialog-summary .flow-dialog-progress { grid-row: span 2; margin: 0; color: $primary-color; font-size: 20px; }
.flow-dialog-summary span { white-space: nowrap; }

.flow-legend { display: flex; flex-wrap: wrap; gap: 8px 16px; align-items: center; padding: 0 2px 12px; color: $text-secondary; font-size: 11px; }
.flow-legend-item { display: inline-flex; gap: 5px; align-items: center; white-space: nowrap; }
.flow-legend-dot { width: 8px; height: 8px; border-radius: 50%; background: #c0c4cc; }
.legend-success { background: $success-color; }.legend-running { background: $primary-color; }.legend-warning { background: $warning-color; }.legend-failed { background: $danger-color; }.legend-pending { background: #c0c4cc; }.legend-reused { background: #9aa5b1; }

.download-task-summary { display: flex; gap: 14px; align-items: flex-start; padding: 28px 8px 34px; border-top: 1px solid $border-lighter; }
.download-summary-mark { display: grid; width: 30px; height: 30px; flex: 0 0 30px; place-items: center; border-radius: 50%; background: $danger-color; color: #fff; font-weight: 700; }
.download-summary-mark.is-success { background: $success-color; }.download-summary-mark.is-running { background: $primary-color; }.download-summary-mark.is-queued { background: #aeb6c2; }
.download-task-summary strong { display: block; color: $text-primary; font-size: 14px; }.download-task-summary p { margin: 8px 0 5px; color: $danger-color; font-size: 13px; line-height: 1.5; }.download-task-summary small { color: $text-secondary; font-size: 12px; }

.task-flow-scroll { overflow-x: auto; padding: 2px 0 12px; border-top: 1px solid $border-lighter; }
.task-flow-canvas { position: relative; min-width: 760px; overflow: hidden; background: var(--vf-surface); }
.flow-lane-band { position: absolute; right: 0; left: 0; z-index: 0; border-top: 1px solid $border-extra-light; }
.flow-lane-band:last-child { border-bottom: 1px solid $border-extra-light; }
.flow-lane-band.is-even { background: color-mix(in srgb, var(--vf-surface-hover) 42%, transparent); }
.flow-lane-label { position: absolute; top: 14px; left: 10px; width: 88px; color: $text-secondary; font-size: 11px; font-weight: 650; line-height: 1.3; text-align: right; }
.task-flow-edges { position: absolute; inset: 0; z-index: 1; overflow: visible; pointer-events: none; }
.flow-edge-underlay { fill: none; stroke: var(--vf-surface); stroke-width: 7; stroke-linecap: round; stroke-linejoin: round; }
.flow-edge { fill: none; stroke-width: 2.2; stroke-linecap: round; stroke-linejoin: round; }
.edge-success .flow-edge { stroke: $success-color; }.edge-running .flow-edge { stroke: $primary-color; }.edge-warning .flow-edge { stroke: $warning-color; }.edge-failed .flow-edge { stroke: $danger-color; }.edge-reused .flow-edge { stroke: #9aa5b1; }.edge-pending .flow-edge { stroke: #b5bdc8; }
.edge-kind-parallel .flow-edge { stroke-dasharray: 5 4; }.edge-kind-fork .flow-edge { stroke-width: 2.6; stroke-dasharray: 8 3; }.edge-kind-join .flow-edge { stroke-width: 2.8; stroke-linecap: square; }.edge-kind-retry .flow-edge { stroke-dasharray: 2 4; }
.arrow-success { fill: $success-color; }.arrow-running { fill: $primary-color; }.arrow-warning { fill: $warning-color; }.arrow-failed { fill: $danger-color; }.arrow-reused { fill: #9aa5b1; }.arrow-pending { fill: #b5bdc8; }
.flow-edge-label { fill: $text-secondary; font-size: 9px; font-weight: 650; paint-order: stroke; stroke: var(--vf-surface); stroke-width: 4px; stroke-linejoin: round; text-anchor: middle; }

.flow-node { --flow-status: #b5bdc8; position: absolute; z-index: 2; display: flex; width: 128px; height: 68px; flex-direction: column; align-items: flex-start; justify-content: center; padding: 8px 22px 8px 12px; border: 1px solid $border-light; border-left: 4px solid var(--flow-status); border-radius: 8px; background: var(--vf-surface-elevated); box-shadow: 0 2px 6px rgba(15, 35, 60, 0.08); color: $text-primary; cursor: pointer; text-align: left; transition: border-color 160ms ease, box-shadow 160ms ease, transform 160ms ease; }
.flow-node:hover, .flow-node:focus-visible { border-color: var(--flow-status); box-shadow: 0 4px 12px rgba(15, 35, 60, 0.14); outline: 0; transform: translateY(-1px); }
.flow-node-status { position: absolute; top: 10px; right: 10px; width: 10px; height: 10px; border-radius: 50%; background: var(--flow-status); box-shadow: 0 0 0 3px color-mix(in srgb, var(--flow-status) 15%, transparent); }
.flow-node strong { overflow: hidden; width: 94px; font-size: 11px; font-weight: 650; line-height: 1.25; text-overflow: ellipsis; white-space: nowrap; }
.flow-node small { max-width: 96px; overflow: hidden; margin-top: 3px; color: $text-secondary; font-size: 9px; line-height: 1.1; text-overflow: ellipsis; white-space: nowrap; }
.flow-node-duration { font-variant-numeric: tabular-nums; }
.flow-node-alert { position: absolute; right: 8px; bottom: 8px; display: grid; width: 14px; height: 14px; place-items: center; border-radius: 50%; background: var(--flow-status); color: #fff; font-size: 9px; font-weight: 700; }
.node-synthetic { border-style: dashed; background: color-mix(in srgb, var(--vf-surface-elevated) 82%, var(--flow-status)); }
.node-synthetic .flow-node-status { width: 11px; height: 11px; border-radius: 2px; transform: rotate(45deg); }
.node-success, .node-confirmed { --flow-status: #{$success-color}; }.node-running { --flow-status: #{$primary-color}; }.node-warning, .node-partial, .node-uncertain, .node-needs_verification, .node-waiting_existing, .node-cancelled, .node-waiting { --flow-status: #{$warning-color}; }.node-failed, .node-abnormal { --flow-status: #{$danger-color}; }.node-reused { --flow-status: #9aa5b1; }.node-reused strong, .node-reused small { color: #7d8792; }

.flow-node-detail { margin-top: 12px; padding: 14px 16px 16px; border-top: 1px solid $border-lighter; background: var(--vf-surface-hover); }
.flow-node-detail-title { display: flex; gap: 10px; align-items: center; justify-content: space-between; }
.flow-detail-heading { display: flex; flex-wrap: wrap; gap: 6px 10px; align-items: baseline; min-width: 0; }.flow-detail-heading strong { color: $text-primary; font-size: 14px; }.flow-detail-kicker { color: $text-secondary; font-size: 11px; }
.flow-detail-message { margin-top: 10px; color: $text-regular; font-size: 12px; line-height: 1.5; }
.flow-detail-notices { display: grid; gap: 6px; margin-top: 10px; }.flow-detail-notices p { display: flex; gap: 8px; margin: 0; font-size: 12px; line-height: 1.5; }.flow-detail-notices p span { flex: 0 0 auto; font-weight: 650; }.flow-warning { color: $warning-color !important; }.flow-error { color: $danger-color !important; }
.flow-node-detail-grid { display: grid; grid-template-columns: 72px 1fr 72px 1fr 40px 1fr; gap: 7px 10px; margin-top: 12px; font-size: 12px; }.flow-node-detail-grid span, .flow-detail-label { color: $text-secondary; }.flow-node-detail-grid b { color: $text-primary; font-weight: 500; }
.flow-dependency-list { display: flex; gap: 12px; margin-top: 12px; font-size: 12px; }.flow-dependency-groups { display: flex; flex-wrap: wrap; gap: 6px 14px; }.flow-dependency-group { color: $text-regular; }.flow-dependency-group b { margin-right: 4px; color: $text-secondary; font-weight: 500; }
.flow-inferred { margin: 10px 0 0; color: $text-secondary !important; font-size: 11px; }
.dependency-tooltip { display: grid; gap: 4px; max-width: 260px; font-size: 11px; }.dependency-tooltip strong { margin-top: 3px; font-size: 12px; }.dependency-tooltip strong:first-child { margin-top: 0; }

@media (max-width: 680px) {
  .flow-dialog-heading { flex-wrap: wrap; padding-right: 4px; }.flow-dialog-title { flex-basis: 100%; }.flow-dialog-summary { grid-template-columns: auto auto auto; }.flow-dialog-summary .flow-dialog-progress { grid-row: span 1; }
  .flow-legend { gap: 7px 12px; }.task-flow-scroll { margin-right: -8px; margin-left: -8px; padding-right: 8px; padding-left: 8px; }.flow-node-detail-grid { grid-template-columns: 64px 1fr 64px 1fr; }.flow-node-detail-grid span:nth-of-type(3) { grid-column: 1; }.flow-node-detail-grid b:nth-of-type(3) { grid-column: 2; }.flow-dependency-list { display: block; }.flow-dependency-groups { margin-top: 6px; }
}
@media (prefers-reduced-motion: reduce) { .flow-node { transition: none !important; }.flow-node:hover, .flow-node:focus-visible { transform: none; } }
</style>
