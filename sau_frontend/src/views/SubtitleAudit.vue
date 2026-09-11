<template>
  <div class="subtitle-audit">
    <section class="audit-heading">
      <div>
        <span class="kicker">LOCAL ADMIN</span>
        <h1>处理审计与异常诊断</h1>
        <p>每一行对应一次处理任务，集中追踪阶段状态、自动适应、风险裁剪、字幕修订与评论筛选。</p>
      </div>
      <el-button :icon="Refresh" :loading="loading" @click="loadList">刷新</el-button>
    </section>

    <section class="audit-filters">
      <el-input v-model="filters.keyword" clearable placeholder="视频标题、视频 ID 或任务 ID" @keyup.enter="search">
        <template #prefix><el-icon><Search /></el-icon></template>
      </el-input>
      <el-select v-model="filters.jobStatus" clearable placeholder="执行状态" @change="search">
        <el-option label="排队中" value="queued" />
        <el-option label="执行中" value="running" />
        <el-option label="等待确认" value="waiting_confirmation" />
        <el-option label="成功" value="success" />
        <el-option label="部分完成" value="partial" />
        <el-option label="失败/异常" value="failed" />
      </el-select>
      <el-select v-model="filters.issue" clearable placeholder="审计范围" @change="search">
        <el-option label="需要关注" value="attention" />
        <el-option label="自动适应" value="auto" />
        <el-option label="评论烧制" value="comments" />
      </el-select>
      <el-select v-model="filters.status" clearable placeholder="字幕修订" @change="search">
        <el-option label="修订成功" value="success" />
        <el-option label="部分回退" value="partial_fallback" />
        <el-option label="LLM 已关闭" value="disabled" />
        <el-option label="LLM 不可用" value="unavailable" />
      </el-select>
      <el-select v-model="filters.safetyStatus" clearable placeholder="广告风险" @change="search">
        <el-option label="等待确认" value="pending" />
        <el-option label="已确认" value="confirmed" />
        <el-option label="检测通过" value="clear" />
        <el-option label="检测不可用" value="unavailable" />
      </el-select>
      <el-select v-model="filters.sort" placeholder="排序方式" @change="search">
        <el-option label="最近保存" value="saved_desc" />
        <el-option label="最早保存" value="saved_asc" />
        <el-option label="最近开始任务" value="job_started_desc" />
        <el-option label="最早开始任务" value="job_started_asc" />
        <el-option label="回退段数最多" value="fallback_desc" />
        <el-option label="字幕修订状态" value="review_status_asc" />
      </el-select>
      <el-button type="primary" @click="search">查询</el-button>
      <el-button :icon="Download" :disabled="!selectedRows.length || exporting" :loading="exporting" @click="exportSelected">导出 {{ selectedRows.length || '' }}</el-button>
      <el-button :icon="Delete" type="danger" plain :disabled="!selectedRows.length || deleting" :loading="deleting" @click="deleteSelected">删除 {{ selectedRows.length || '' }}</el-button>
    </section>

    <section class="audit-table-wrap">
      <el-table ref="auditTable" v-loading="loading" :data="items" row-key="jobId" @selection-change="handleSelectionChange" @row-click="openDetail">
        <el-table-column type="selection" width="46" />
        <el-table-column prop="originalTitle" label="处理任务" min-width="320">
          <template #default="{ row }">
            <div class="title-stack">
              <div class="title-line" :title="`${row.chineseTitle || '原题中文翻译未生成'}｜${row.originalTitle || row.title || '未命名视频'}`">
                <strong class="title">{{ row.chineseTitle || '原题中文翻译未生成' }}</strong>
                <span class="original-title">｜{{ row.originalTitle || row.title || '未命名视频' }}</span>
              </div>
              <span class="muted author">任务 {{ shortJobId(row.jobId) }} · {{ row.processVersion || '默认处理' }} · {{ formatTime(row.jobStartedAt) }}</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="执行进度" width="136">
          <template #default="{ row }"><el-tag size="small" :type="jobType(row.jobStatus)">{{ jobLabel(row.jobStatus) }}</el-tag><span class="table-stage">{{ stepLabel(row.jobStep) }}</span></template>
        </el-table-column>
        <el-table-column label="审计结论" min-width="240"><template #default="{ row }"><div class="audit-tags"><el-tag size="small" :type="sourceSubtitleType(row.sourceSubtitleStatus)">自动适应：{{ sourceSubtitleLabel(row.sourceSubtitleStatus, row.sourceSubtitleClassification) }}</el-tag><el-tag size="small" :type="safetyTagType(row.contentSafetyStatus)">风险：{{ safetyLabel(row.contentSafetyStatus, row.contentSafetyRiskCount) }}</el-tag><el-tag size="small" :type="commentAuditType(row)">评论：{{ commentAuditLabel(row) }}</el-tag></div></template></el-table-column>
        <el-table-column label="异常" width="128"><template #default="{ row }"><el-tag size="small" :type="row.hasAttention ? 'warning' : 'success'">{{ row.hasAttention ? issueLabel(row) : '未发现降级' }}</el-tag></template></el-table-column>
        <el-table-column label="最近更新" width="165"><template #default="{ row }">{{ formatTime(row.savedAt) }}</template></el-table-column>
        <el-table-column label="查看" width="74" fixed="right"><template #default="{ row }"><el-button link type="primary" @click.stop="openDetail(row)">详情</el-button></template></el-table-column>
      </el-table>
      <el-empty v-if="!loading && !items.length" description="暂无处理任务。" :image-size="82" />
      <div v-if="total > pageSize" class="pager"><el-pagination v-model:current-page="page" :page-size="pageSize" :total="total" layout="prev, pager, next" @current-change="loadList" /></div>
    </section>

    <el-drawer v-model="drawerVisible" title="处理审查详情" direction="rtl" size="min(920px, 92vw)" append-to-body>
      <template v-if="detailLoading"><div class="detail-loading"><el-icon class="is-loading"><Loading /></el-icon>正在读取完整字幕</div></template>
      <template v-else-if="detail">
        <span ref="detailTop" class="detail-top-anchor" />
        <div class="detail-meta">
          <div>
            <strong>{{ detail.chineseTitle || '原题中文翻译未生成' }}</strong>
            <span>{{ detail.originalTitle || detail.title || '未命名视频' }}</span>
            <span>任务 {{ detail.jobId }} · 开始 {{ formatTime(detail.jobStartedAt) }}</span>
          </div>
          <el-tag :type="jobType(detail.jobStatus)">{{ jobLabel(detail.jobStatus) }}</el-tag>
        </div>
        <section class="task-summary">
          <div><span>当前阶段</span><strong>{{ stepLabel(detail.jobStep) }}</strong></div>
          <div><span>字幕修订</span><strong>{{ reviewLabel(detail.reviewStatus) }}</strong></div>
          <div><span>自动适应</span><strong>{{ sourceSubtitleLabel(detail.sourceSubtitleAnalysis?.status, detail.sourceSubtitleAnalysis?.classification) }}</strong></div>
          <div><span>异常状态</span><strong>{{ issueLabel(detail) }}</strong></div>
        </section>
        <el-alert v-if="reviewNote(detail)" :type="reviewType(detail)" :closable="false" show-icon :title="reviewNote(detail)" />
        <div v-if="retriedBatches.length || fallbackBatches.length" class="issue-jump">
          <el-tooltip content="回到详情顶部" placement="bottom">
            <el-button class="issue-jump-top" size="small" circle plain :icon="Top" aria-label="回到详情顶部" @click="scrollToDetailTop" />
          </el-tooltip>
          <span class="issue-jump-label">问题定位</span>
          <span class="issue-jump-divider" aria-hidden="true" />
          <el-button v-if="retriedBatches.length" size="small" type="warning" plain :icon="WarningFilled" @click="jumpToBatch('retried')">首次失败后重试成功 {{ retriedBatches.length }}</el-button>
          <el-button v-if="fallbackBatches.length" size="small" type="danger" plain :icon="CircleCloseFilled" @click="jumpToBatch('fallback')">回退初译 {{ fallbackBatches.length }}</el-button>
        </div>
        <el-tabs v-model="activeTab">
          <el-tab-pane label="阶段时间线" name="timeline">
            <el-empty v-if="!workflowEvents.length" description="该历史任务未保留阶段事件。" :image-size="72" />
            <el-timeline v-else class="workflow-timeline">
              <el-timeline-item v-for="event in workflowEvents" :key="event.id" :type="eventType(event)" :timestamp="timelineTime(event)" placement="top">
                <div class="timeline-event"><strong>{{ event.stageLabel }}</strong><el-tag size="small" :type="eventType(event)">{{ eventLabel(event) }}</el-tag></div>
                <p>{{ event.message || event.metadata?.reason || '阶段未提供说明' }}</p>
                <span v-if="event.durationSeconds" class="timeline-meta">耗时 {{ formatDuration(event.durationSeconds) }}</span>
              </el-timeline-item>
            </el-timeline>
          </el-tab-pane>
          <el-tab-pane v-if="detail.subtitleMode === 'auto' || Object.keys(detail.sourceSubtitleAnalysis || {}).length" label="自动适应" name="source-subtitles">
            <section class="auto-decision">
              <div><span>判断结论</span><strong>{{ sourceSubtitleLabel(detail.sourceSubtitleAnalysis?.status, detail.sourceSubtitleAnalysis?.classification) }}</strong></div>
              <div><span>实际动作</span><strong>{{ sourceActionLabel(detail.sourceSubtitleAnalysis?.decision?.effectiveAction) }}</strong></div>
              <div v-if="detail.sourceSubtitleAnalysis?.fallbackSource"><span>判断来源</span><strong>多模态不可用，已切换本地 OCR</strong></div>
              <div v-if="detail.sourceSubtitleAnalysis?.confidence"><span>OCR 置信度</span><strong>{{ detail.sourceSubtitleAnalysis.confidence }} · {{ ((detail.sourceSubtitleAnalysis.confidenceScore || 0) * 100).toFixed(1) }}%</strong></div>
              <p>{{ detail.sourceSubtitleAnalysis?.reason || '该历史任务没有保存自动适应判断摘要。' }}</p>
            </section>
            <section v-if="sourceAttempts.length" class="attempt-list"><div class="section-caption">判断尝试</div><div v-for="attempt in sourceAttempts" :key="attempt.attempt" class="attempt-row"><el-tag size="small" :type="attempt.status === 'success' ? 'success' : 'warning'">第 {{ attempt.attempt }} 次 {{ attempt.status === 'success' ? '完成' : '失败' }}</el-tag><span>{{ attempt.maxTokens || '—' }} Token 上限</span><span>{{ attempt.reason || '结果有效' }}</span></div></section>
            <section v-if="sourceRuntime && Object.keys(sourceRuntime).length" class="runtime-summary"><div class="section-caption">运行环境摘要</div><el-tag size="small" :type="sourceRuntime.multimodalConfigured ? 'success' : 'danger'">模型配置 {{ sourceRuntime.multimodalConfigured ? '可用' : '缺失' }}</el-tag><el-tag size="small" :type="sourceRuntime.visionReady ? 'success' : 'warning'">视觉输入 {{ sourceRuntime.visionReady ? '可用' : '不可用' }}</el-tag><el-tag size="small" :type="sourceRuntime.framesAvailable ? 'success' : 'warning'">{{ sourceRuntime.frameExtractor || 'ffmpeg' }} {{ sourceRuntime.framesAvailable ? '已抽帧' : '未抽帧' }}</el-tag><span>{{ sourceRuntime.model || '未选择模型' }}</span></section>
            <section v-if="sourceFrames.length" class="source-frame-section"><div class="section-caption">判断帧 {{ sourceFrames.length }} / 12</div><div class="source-frame-grid"><figure v-for="frame in sourceFrames" :key="frame.frameIndex"><el-image :src="sourceFrameUrl(frame.frameIndex)" :preview-src-list="sourceFrameUrls" :initial-index="sourceFrames.indexOf(frame)" fit="cover" alt="自动适应判断帧" /><figcaption>{{ formatClock(frame.timestampSeconds) }}</figcaption></figure></div></section>
            <el-alert v-else title="该任务创建时未保留帧证据，不能回溯重跑或改写历史判断。" type="info" :closable="false" show-icon />
          </el-tab-pane>
          <el-tab-pane v-if="detail.contentSafety && Object.keys(detail.contentSafety).length" label="风险裁剪" name="safety">
            <section class="safety-summary">
              <div><strong>{{ safetyLabel(detail.contentSafety.status, (detail.contentSafety.risks || []).length) }}</strong><span>{{ detail.contentSafety.decision ? `已决议：${detail.contentSafety.decision === 'trim' ? '裁剪' : '标记安全'}` : '需要管理员确认后继续处理' }}</span></div>
              <a :href="detail.url" target="_blank" rel="noopener">打开 YouTube 原视频</a>
            </section>
            <video v-if="sourcePreviewUrl" ref="previewVideo" class="safety-video" :src="sourcePreviewUrl" crossorigin="use-credentials" controls preload="metadata" />
            <section v-for="(risk, index) in detail.contentSafety.risks || []" :key="`${risk.start}-${risk.end}`" class="safety-risk">
              <div><strong>风险片段 {{ index + 1 }}</strong><el-tag size="small" type="warning">{{ formatClock(risk.start) }} - {{ formatClock(risk.end) }}</el-tag><el-button link type="primary" @click="playAt(risk.start)">跳转播放</el-button></div>
              <p>{{ risk.evidence || '模型未提供证据摘要' }}</p><span>{{ (risk.signals || []).join('、') || '连续推广语境' }}</span>
            </section>
            <template v-if="detail.jobStatus === 'waiting_confirmation' && detail.contentSafety.status !== 'confirmed'">
              <el-input v-model="trimRangeText" type="textarea" :rows="4" placeholder="每行一个裁剪区间，例如 10:04.6-11:12.7" />
              <div class="safety-actions">
                <el-button type="primary" :loading="safetySubmitting" @click="confirmSafety('trim', true)">按建议裁剪并继续</el-button>
                <el-button :loading="safetySubmitting" @click="confirmSafety('trim')">按填写区间继续</el-button>
              </div>
              <el-input v-model="safeReason" maxlength="160" show-word-limit placeholder="标记安全原因（必填）" />
              <el-button type="success" plain :loading="safetySubmitting" @click="confirmSafety('safe')">标记安全并继续</el-button>
            </template>
          </el-tab-pane>
          <el-tab-pane v-if="commentReviewItems.length || detail.commentBurnEnabled" label="评论筛选" name="comments">
            <section class="comment-summary">
              <div><strong>已选中 {{ selectedCommentItems.length }} 条</strong><span>展示烧制前的原文与中文结果</span></div>
              <div><strong>其余 {{ rejectedCommentItems.length }} 条</strong><span>保留未入选或规则过滤原因</span></div>
            </section>
            <section v-if="selectedCommentItems.length" class="comment-review-section">
              <div class="comment-section-heading"><strong>选中的评论</strong><span>最多 20 条</span></div>
              <el-table :data="selectedCommentItems" size="small" class="comment-table">
                <el-table-column label="评论" min-width="260">
                  <template #default="{ row }"><strong>{{ row.author || '未知用户' }}</strong><span class="comment-time">{{ row.timeText || '—' }} · 点赞 {{ row.likeCount || 0 }}</span><p class="comment-original">{{ row.text || '—' }}</p></template>
                </el-table-column>
                <el-table-column label="中文" min-width="230"><template #default="{ row }">{{ row.translationZh || (row.translationRequired ? '翻译未生成' : '原文为中文，无需翻译') }}</template></el-table-column>
                <el-table-column label="结果" width="116"><template #default="{ row }"><el-tag type="success" size="small">{{ row.filterReason }}</el-tag></template></el-table-column>
              </el-table>
            </section>
            <section v-if="rejectedCommentItems.length" class="comment-review-section">
              <div class="comment-section-heading"><strong>其余抓取评论</strong><span>过滤或未入选原因</span></div>
              <el-table :data="rejectedCommentItems" size="small" class="comment-table">
                <el-table-column label="评论" min-width="310"><template #default="{ row }"><strong>{{ row.author || '未知用户' }}</strong><span class="comment-time">{{ row.timeText || '—' }} · 点赞 {{ row.likeCount || 0 }}</span><p class="comment-original">{{ row.text || '—' }}</p></template></el-table-column>
                <el-table-column label="过滤原因" min-width="190"><template #default="{ row }"><el-tag type="info" size="small">{{ row.filterReason || '未入选' }}</el-tag></template></el-table-column>
              </el-table>
            </section>
            <el-empty v-if="!commentReviewItems.length" description="该任务未开启评论烧制，或为旧任务，未保留评论筛选明细。" :image-size="72" />
          </el-tab-pane>
          <el-tab-pane label="字幕对照" name="subtitles">
            <section v-for="batch in reviewBatches" :id="`review-batch-${batch.key}`" :key="batch.key" class="review-batch" :class="{ 'is-fallback': batchState(batch) === 'fallback', 'is-retried': batchState(batch) === 'retried' }">
              <div class="batch-heading">
                <div><strong>第 {{ batch.number }} 批</strong><span>{{ batch.range }} · {{ batch.items.length }} 段</span></div>
                <el-tag size="small" :type="batchTagType(batch)">{{ batchLabel(batch) }}</el-tag>
              </div>
              <el-alert v-if="batchState(batch) !== 'success'" :type="batchState(batch) === 'fallback' ? 'error' : 'warning'" :closable="false" :title="batchReason(batch)" />
              <div class="batch-columns"><span>{{ sourceColumnLabel }}</span><span>LLM 修订结果</span></div>
              <div v-for="item in batch.items" :key="item.key" class="batch-segment">
                <time>{{ formatRange(item.initial) }}</time>
                <div><p class="source">{{ item.initial.text || '—' }}</p><p>{{ item.initial.subtitle || '—' }}</p></div>
                <div>{{ item.reviewed.subtitle || (batch.status === 'fallback' ? '已回退 Google 初译' : '—') }}</div>
              </div>
            </section>
            <el-empty v-if="!reviewBatches.length" description="该任务没有可审查的中文字幕段落。" :image-size="72" />
          </el-tab-pane>
          <el-tab-pane v-if="detail.diagnostics?.length" label="模型诊断" name="diagnostics">
            <section v-for="(item, index) in detail.diagnostics" :key="`${item.createdAt}-${index}`" class="diagnostic">
              <div class="diagnostic-meta"><strong>{{ item.operation || '模型请求' }}</strong><span>{{ item.model }} · 第 {{ item.attempt }} 次 · {{ formatTime(item.createdAt) }}</span></div>
              <div class="violations"><el-tag v-for="violation in item.violations" :key="violation" type="warning" size="small">{{ violation }}</el-tag></div>
              <div class="diagnostic-stats">{{ item.promptTokens }} 输入 / {{ item.completionTokens }} 输出 / {{ item.totalTokens }} Token · {{ Math.round(item.latencyMs) }} ms · {{ item.category || 'contract_validation' }}</div>
              <pre>{{ formatJson(item.rawOutput) }}</pre>
            </section>
          </el-tab-pane>
        </el-tabs>
      </template>
    </el-drawer>
  </div>
</template>

<script setup>
import { computed, nextTick, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { CircleCloseFilled, Delete, Download, Loading, Refresh, Search, Top, WarningFilled } from '@element-plus/icons-vue'
import { subtitleAuditApi } from '@/api/subtitleAudit'
import { youtubeApi } from '@/api/youtube'
import { formatBeijingTime } from '@/utils/time'

const loading = ref(false); const detailLoading = ref(false); const items = ref([]); const total = ref(0)
const route = useRoute()
const page = ref(1); const pageSize = 20; const filters = ref({ keyword: '', status: '', safetyStatus: '', jobStatus: '', issue: '', sort: 'saved_desc' })
const drawerVisible = ref(false); const detail = ref(null); const detailTop = ref(null); const activeTab = ref('subtitles')
const auditTable = ref(null); const selectedRows = ref([]); const exporting = ref(false); const deleting = ref(false)
const trimRangeText = ref(''); const safeReason = ref(''); const safetySubmitting = ref(false); const previewVideo = ref(null)
const loadList = async () => { loading.value = true; try { const res = await subtitleAuditApi.list({ ...filters.value, page: page.value, pageSize }); const data = res?.data || {}; items.value = data.items || []; total.value = data.total || 0; selectedRows.value = []; auditTable.value?.clearSelection() } catch (error) { ElMessage.error(error?.message || '读取审查记录失败') } finally { loading.value = false } }
const search = () => { page.value = 1; loadList() }
const handleSelectionChange = rows => { selectedRows.value = rows }
const openDetail = async (row, column) => { if (column?.type === 'selection') return; drawerVisible.value = true; detail.value = null; activeTab.value = 'timeline'; detailLoading.value = true; try { const res = await subtitleAuditApi.detail(row.jobId); detail.value = res?.data || null; const risks = detail.value?.contentSafety?.risks || []; trimRangeText.value = risks.map(item => `${formatClock(item.start)}-${formatClock(item.end)}`).join('\n'); safeReason.value = ''; if (detail.value?.sourceSubtitleAnalysis?.status === 'degraded') activeTab.value = 'source-subtitles'; else if (detail.value?.jobStatus === 'failed') activeTab.value = 'timeline' } catch (error) { ElMessage.error(error?.message || '读取审查详情失败') } finally { detailLoading.value = false } }
const formatTime = value => value ? formatBeijingTime(value) : '—'
const formatRange = item => `${Number(item?.start || 0).toFixed(1)}s - ${Number(item?.end || 0).toFixed(1)}s`
const formatClock = value => { const seconds = Math.max(0, Number(value || 0)); const minutes = Math.floor(seconds / 60); return `${String(minutes).padStart(2, '0')}:${(seconds % 60).toFixed(1).padStart(4, '0')}` }
const sourceLanguageLabel = value => ({ 'zh-CN': '中文', en: '英文', ja: '日语', ko: '韩语', es: '西班牙语', fr: '法语', de: '德语', ru: '俄语' }[value] || (value ? `其他语言（${value}）` : '未知'))
const sourceColumnLabel = computed(() => `原音识别文本（ASR 检测主语言：${sourceLanguageLabel(detail.value?.sourceLanguage)}；混合语种以主语言为准）/ 中文初译`)
const safetyLabel = (status, count = 0) => ({ pending: `待确认 ${count} 段`, confirmed: '已确认', clear: '检测通过', unavailable: '检测不可用', not_enabled: '未启用' }[status] || '未启用')
const safetyTagType = status => ({ pending: 'warning', confirmed: 'success', clear: 'success', unavailable: 'danger' }[status] || 'info')
const sourcePreviewUrl = computed(() => detail.value?.jobId ? youtubeApi.getSourcePreviewUrl(detail.value.jobId) : '')
const sourceFrames = computed(() => Array.isArray(detail.value?.sourceSubtitleAnalysis?.evidenceFrames) ? detail.value.sourceSubtitleAnalysis.evidenceFrames : [])
const sourceAttempts = computed(() => Array.isArray(detail.value?.sourceSubtitleAnalysis?.attempts) ? detail.value.sourceSubtitleAnalysis.attempts : [])
const sourceRuntime = computed(() => detail.value?.sourceSubtitleAnalysis?.runtime || {})
const sourceFrameUrl = index => detail.value?.jobId ? subtitleAuditApi.sourceSubtitleFrame(detail.value.jobId, index) : ''
const sourceFrameUrls = computed(() => sourceFrames.value.map(frame => sourceFrameUrl(frame.frameIndex)))
const workflowEvents = computed(() => Array.isArray(detail.value?.workflowEvents) ? detail.value.workflowEvents : [])
const parseClock = value => { const match = String(value || '').trim().match(/^(\d{1,3}):(\d{2}(?:\.\d+)?)$/); if (!match) throw new Error('时间格式应为 mm:ss 或 mm:ss.s'); return Number(match[1]) * 60 + Number(match[2]) }
const parseTrimRanges = () => trimRangeText.value.split(/[\n,]+/).filter(Boolean).map(line => { const parts = line.trim().split(/\s*-\s*/); if (parts.length !== 2) throw new Error('每行裁剪区间应为 mm:ss-mm:ss'); return { start: parseClock(parts[0]), end: parseClock(parts[1]) } })
const playAt = value => { if (!previewVideo.value) return; previewVideo.value.currentTime = Math.max(0, Number(value || 0) - 4); previewVideo.value.play().catch(() => {}) }
const confirmSafety = async (decision, useSuggested = false) => { try { const ranges = decision === 'trim' ? (useSuggested ? (detail.value?.contentSafety?.risks || []).map(item => ({ start: item.start, end: item.end })) : parseTrimRanges()) : []; safetySubmitting.value = true; await youtubeApi.confirmContentSafety(detail.value.jobId, { decision, ranges, reason: safeReason.value }); ElMessage.success('视频处理确认已提交'); await openDetail({ jobId: detail.value.jobId }) } catch (error) { ElMessage.error(error?.message || '视频处理确认失败') } finally { safetySubmitting.value = false } }
const failedAttempts = batch => (batch?.attempts || []).filter(item => ['contract_failed', 'failed'].includes(item?.status))
const batchState = batch => batch?.status === 'fallback' ? 'fallback' : failedAttempts(batch).length ? 'retried' : 'success'
const batchTagType = batch => ({ fallback: 'danger', retried: 'warning', success: 'success' }[batchState(batch)])
const batchLabel = batch => ({ fallback: '修订失败，已回退初译', retried: '首次失败，重试成功', success: '修订完成' }[batchState(batch)])
const batchReason = batch => {
  const reasons = failedAttempts(batch).map(item => `第 ${item.attempt || '—'} 次：${item.reason || item.category || '未返回原因'}`)
  if (reasons.length) return reasons.join('；')
  return batch?.reason || '该批修订失败，已回退 Google 初译。'
}
const reviewBatches = computed(() => {
  const initial = detail.value?.initialSegments || []; const reviewed = detail.value?.reviewedSegments || []
  const batches = detail.value?.reviewBatches || []
  if (!batches.length && initial.length) return [{ number: 1, indexes: initial.map((_, index) => index), status: detail.value?.reviewStatus === 'partial_fallback' ? 'fallback' : 'success', reason: detail.value?.reviewStatus === 'partial_fallback' ? '历史任务未保存批次失败原因。' : '', key: 'legacy-1' }]
  return batches.slice().sort((a, b) => Number(a.number || 0) - Number(b.number || 0)).map((batch, batchIndex) => {
    const indexes = (batch.indexes || []).map(Number).filter(index => index >= 0 && index < initial.length)
    const items = indexes.map(index => ({ initial: initial[index], reviewed: reviewed[index] || {}, key: `${batch.number}-${index}` }))
    return { ...batch, indexes, items, key: `${batch.number}-${batchIndex}`, range: items.length ? `${formatRange(items[0].initial).split(' - ')[0]} - ${formatRange(items[items.length - 1].initial).split(' - ')[1]}` : '时间未知' }
  })
})
const commentReviewItems = computed(() => Array.isArray(detail.value?.commentReviewItems) ? detail.value.commentReviewItems : [])
const selectedCommentItems = computed(() => commentReviewItems.value.filter(item => item.status === 'selected'))
const rejectedCommentItems = computed(() => commentReviewItems.value.filter(item => item.status !== 'selected'))
const retriedBatches = computed(() => reviewBatches.value.filter(batch => batchState(batch) === 'retried'))
const fallbackBatches = computed(() => reviewBatches.value.filter(batch => batchState(batch) === 'fallback'))
const jumpPositions = { retried: 0, fallback: 0 }
const scrollToDetailTop = () => detailTop.value?.scrollIntoView({ behavior: 'smooth', block: 'start' })
const jumpToBatch = async state => {
  const batches = state === 'retried' ? retriedBatches.value : fallbackBatches.value
  if (!batches.length) return
  activeTab.value = 'subtitles'; await nextTick()
  const index = jumpPositions[state] % batches.length; jumpPositions[state] += 1
  const batch = batches[index]; document.getElementById(`review-batch-${batch.key}`)?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  ElMessage.info(`已定位第 ${batch.number} 批（${index + 1}/${batches.length}）`)
}
const formatJson = value => { try { return JSON.stringify(JSON.parse(value), null, 2) } catch (_) { return value || '—' } }
const shortJobId = value => value ? String(value).slice(0, 8) : '—'
const stepLabel = value => ({ queued: '等待执行', download: '下载', transcript: '语音转写', source_subtitle_analysis: '自动适应', subtitle: '字幕修订', subtitle_burn: '字幕烧制', body_burn: '正片烧制', content_safety_confirm: '等待风险确认', content_safety_detect: '风险检测', analysis: '内容分析', editing: '片头拼接', publish: '发布', done: '已完成', failed: '失败', abnormal: '异常' }[value] || value || '—')
const jobLabel = value => ({ queued: '排队中', running: '执行中', success: '成功', reused: '复用成功', partial: '部分完成', failed: '失败', abnormal: '异常', waiting_confirmation: '等待确认', waiting_publish: '等待发布', needs_verification: '待核验', cancelled: '已取消' }[value] || value || '—')
const jobType = value => ({ success: 'success', reused: 'success', failed: 'danger', abnormal: 'danger', partial: 'warning', running: 'warning', queued: 'info', waiting_confirmation: 'warning', waiting_publish: 'warning' }[value] || 'info')
const sourceSubtitleLabel = (status, classification) => status === 'degraded' ? '降级执行' : ({ zh: '保留中文原字幕', none: '直接烧制字幕', non_zh: '遮挡后烧制', unknown: '默认遮挡烧制' }[classification] || (status === 'skipped' ? '未启用判断' : '未记录'))
const sourceSubtitleType = status => ({ success: 'success', degraded: 'warning', skipped: 'info' }[status] || 'info')
const sourceActionLabel = value => ({ original_zh: '保留原字幕', burn: '烧制字幕', mask_and_burn: '遮挡后烧制', original: '保留原字幕' }[value] || '按默认策略执行')
const issueLabel = value => { if (value?.jobStatus === 'failed' || value?.jobStatus === 'abnormal') return value.errorReason || '任务失败'; if (value?.sourceSubtitleStatus === 'degraded' || value?.sourceSubtitleAnalysis?.status === 'degraded') return '自动适应降级'; if ((value?.fallbackSegmentCount || 0) > 0) return `字幕回退 ${value.fallbackSegmentCount} 段`; if (value?.reviewStatus === 'partial_fallback') return '字幕部分回退'; return '未发现降级' }
const eventType = event => event?.status === 'failed' ? 'danger' : (event?.status === 'warning' || event?.metadata?.status === 'degraded') ? 'warning' : event?.status === 'success' ? 'success' : 'primary'
const eventLabel = event => event?.status === 'warning' || event?.metadata?.status === 'degraded' ? '降级' : ({ success: '完成', failed: '失败', running: '进行中' }[event?.status] || event?.status || '等待')
const timelineTime = event => `${formatTime(event?.startedAt)}${event?.durationSeconds ? ` · ${formatDuration(event.durationSeconds)}` : ''}`
const formatDuration = value => `${Number(value || 0).toFixed(Number(value || 0) < 10 ? 1 : 0)} 秒`
const reviewLabel = value => ({ success: 'LLM 修订成功', partial_fallback: '部分回退初译', disabled: 'LLM 已关闭', unavailable: 'LLM 不可用', empty: '无字幕段落' }[value] || '审查状态未知')
const commentAuditLabel = row => row.hasCommentAudit ? '已记录' : row.commentBurnEnabled ? '处理中/无记录' : '未开启'
const commentAuditType = row => row.hasCommentAudit ? 'success' : row.commentBurnEnabled ? 'warning' : 'info'
const reviewType = value => {
  const batches = value?.reviewBatches || []
  if (batches.some(item => batchState(item) === 'fallback')) return 'error'
  if (batches.some(item => batchState(item) === 'retried')) return 'warning'
  return value?.reviewStatus === 'success' ? 'success' : value?.reviewStatus === 'partial_fallback' ? 'warning' : 'info'
}
const reviewNote = value => {
  const failed = (value.reviewBatches || []).filter(item => item.status === 'fallback')
  if (failed.length) return `有 ${failed.length} 批修订失败，已回退 Google 初译。失败原因：${failed.map(batchReason).join('；')}`
  const retried = (value.reviewBatches || []).filter(item => batchState(item) === 'retried')
  if (retried.length) return `有 ${retried.length} 批首次失败后重试成功。失败原因：${retried.map(batchReason).join('；')}`
  if (value.reviewStatus === 'partial_fallback') return '有 1 批修订失败，已回退 Google 初译。失败原因：历史任务未保存批次失败原因。'
  return value.reviewStatus === 'success' ? '' : '本批次未完成 LLM 修订，右侧内容为 Google 初译或原始输出。'
}
const escapeMarkdown = value => String(value || '—').replace(/([\\`*_{}\[\]<>])/g, '\\$1')
const truncate = (value, limit = 6000) => { const text = String(value || ''); return text.length > limit ? `${text.slice(0, limit)}\n\n[内容已截断，仅保留前 ${limit} 个字符]` : text }
const batchEntries = audit => {
  const initial = audit.initialSegments || []; const reviewed = audit.reviewedSegments || []
  const batches = audit.reviewBatches?.length ? audit.reviewBatches : [{ number: 1, indexes: initial.map((_, index) => index), status: audit.reviewStatus === 'partial_fallback' ? 'fallback' : 'success', reason: audit.reviewStatus === 'partial_fallback' ? '历史任务未保存批次失败原因。' : '' }]
  return batches.slice().sort((a, b) => Number(a.number || 0) - Number(b.number || 0)).map(batch => ({ ...batch, items: (batch.indexes || []).map(Number).filter(index => index >= 0 && index < initial.length).map(index => ({ initial: initial[index], reviewed: reviewed[index] || {} })) }))
}
const auditMarkdown = audits => [
  '# Vidferry 字幕审查导出', '', `导出时间：${formatTime(new Date().toISOString())}`, `记录数：${audits.length}`, '',
  ...audits.flatMap((audit, auditIndex) => {
    const batches = batchEntries(audit)
    const header = [`## ${auditIndex + 1}. ${escapeMarkdown(audit.title)}`, '', `- 视频 ID：${escapeMarkdown(audit.videoId)}`, `- 任务 ID：${escapeMarkdown(audit.jobId)}`, `- ASR 检测主语言：${sourceLanguageLabel(audit.sourceLanguage)}（混合语种以主语言为准）`, `- 任务状态：${escapeMarkdown(jobLabel(audit.jobStatus))}`, `- 审查状态：${escapeMarkdown(reviewLabel(audit.reviewStatus))}`, `- 回退段数：${audit.fallbackSegmentCount || 0}`, `- 保存时间：${formatTime(audit.savedAt)}`, '', '### 修订批次与字幕对照', '']
    const subtitle = batches.flatMap(batch => [`#### 第 ${batch.number || '—'} 批（${batch.status === 'fallback' ? '修订失败，已回退 Google 初译' : '修订完成'}）`, batch.status === 'fallback' ? `失败原因：${escapeMarkdown(batch.reason || '未返回原因')}` : '', ...batch.items.flatMap(item => [`- 时间：${formatRange(item.initial)}`, `  - 原音识别文本：${escapeMarkdown(item.initial.text)}`, `  - 中文初译：${escapeMarkdown(item.initial.subtitle)}`, `  - LLM 修订：${escapeMarkdown(item.reviewed.subtitle || (batch.status === 'fallback' ? item.initial.subtitle : '—'))}`]), ''])
    const diagnostics = (audit.diagnostics || []).flatMap((item, index) => [`#### 诊断 ${index + 1}`, `- 操作：${escapeMarkdown(item.operation)}`, `- 模型：${escapeMarkdown(item.model)}`, `- 第 ${item.attempt || 1} 次，耗时 ${Math.round(item.latencyMs || 0)} ms，分类：${escapeMarkdown(item.category || 'contract_validation')}`, `- 违反项：${(item.violations || []).map(escapeMarkdown).join('、') || '—'}`, '', '```text', truncate(item.rawOutput), '```', ''])
    return [...header, ...subtitle, ...(diagnostics.length ? ['### 模型诊断', '', ...diagnostics] : []), '---', '']
  })
].join('\n')
const exportSelected = async () => {
  exporting.value = true
  try {
    const audits = await Promise.all(selectedRows.value.map(async row => (await subtitleAuditApi.detail(row.jobId))?.data))
    const blob = new Blob([auditMarkdown(audits.filter(Boolean))], { type: 'text/markdown;charset=utf-8' }); const url = URL.createObjectURL(blob); const link = document.createElement('a')
    link.href = url; link.download = `vidferry_subtitle_audit_${new Date().toISOString().replace(/[-:]/g, '').replace(/\.\d+Z$/, '')}.md`; document.body.appendChild(link); link.click(); link.remove(); URL.revokeObjectURL(url)
    ElMessage.success(`已导出 ${audits.filter(Boolean).length} 条审查记录`)
  } catch (error) { ElMessage.error(error?.message || '导出审查记录失败') } finally { exporting.value = false }
}
const deleteSelected = async () => {
  const selectedJobIds = selectedRows.value.map(row => row.jobId); const count = selectedJobIds.length
  try { await ElMessageBox.confirm(`将清理 ${count} 条记录对应的下载、处理、字幕、分析和任务中间产物；视频线索和已发布平台记录会保留，用于防止重复发布。`, '确认清理', { type: 'warning', confirmButtonText: '清理中间产物', cancelButtonText: '取消' }) } catch (_) { return }
  deleting.value = true
  try { const res = await subtitleAuditApi.remove(selectedJobIds); ElMessage.success(`已清理 ${res?.data?.deletedCount || 0} 条处理记录`); if (drawerVisible.value && detail.value && selectedJobIds.includes(detail.value.jobId)) drawerVisible.value = false; await loadList() } catch (error) { ElMessage.error(error?.message || '清理处理历史失败') } finally { deleting.value = false }
}
onMounted(async () => { await loadList(); if (route.query.jobId) await openDetail({ jobId: String(route.query.jobId) }) })
</script>

<style scoped lang="scss">
@use '@/styles/variables.scss' as *;
.subtitle-audit { max-width: 1440px; margin: 0 auto; }
.audit-heading { display:flex; justify-content:space-between; align-items:flex-start; gap:16px; padding:4px 0 18px; } .kicker { color:var(--vf-primary); font-size:11px; font-weight:700; } h1 { margin:4px 0 6px; font-size:22px; } .audit-heading p,.muted,.detail-meta span { color:$text-secondary; font-size:12px; } .audit-filters { display:flex; gap:10px; margin-bottom:14px; } .audit-filters .el-input { max-width:380px; } .audit-filters .el-select { width:150px; }
.audit-table-wrap { overflow:hidden; border:1px solid $border-light; border-radius:8px; background:var(--vf-surface); } .title-stack { min-width:0; } .title-line { display:flex; min-width:0; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; } .title { overflow:hidden; text-overflow:ellipsis; white-space:nowrap; } .original-title { flex:1; min-width:0; overflow:hidden; color:$text-secondary; text-overflow:ellipsis; white-space:nowrap; } .muted { display:block; margin-top:5px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; } .author { margin-top:4px; } .table-stage { display:block; margin-top:5px; color:$text-secondary; font-size:12px; } .audit-tags { display:flex; flex-wrap:wrap; gap:5px; } .pager { display:flex; justify-content:flex-end; padding:12px 16px; border-top:1px solid $border-lighter; }
.detail-loading { display:flex; align-items:center; gap:8px; color:$text-secondary; } .detail-top-anchor { display:block; height:0; } .detail-meta { display:flex; justify-content:space-between; align-items:center; gap:12px; margin-bottom:14px; } .detail-meta div { display:grid; gap:4px; min-width:0; } .detail-meta strong,.detail-meta span { overflow:hidden; text-overflow:ellipsis; white-space:nowrap; } .task-summary { display:grid; grid-template-columns:repeat(4, minmax(0, 1fr)); gap:1px; margin:0 0 14px; border:1px solid $border-light; background:$border-light; } .task-summary div { min-width:0; padding:9px 10px; background:var(--vf-surface); } .task-summary span,.task-summary strong { display:block; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; } .task-summary span { margin-bottom:4px; color:$text-secondary; font-size:11px; } .task-summary strong { font-size:12px; }
.issue-jump { position:sticky; top:0; z-index:2; display:flex; align-items:center; flex-wrap:wrap; gap:8px; margin:12px 0 4px; padding:8px 10px; border:1px solid var(--vf-border); border-radius:6px; box-shadow:var(--vf-shadow-sm); background:var(--vf-surface-elevated); color:$text-secondary; font-size:12px; } .issue-jump-top { color:var(--vf-text-regular); } .issue-jump-label { color:$text-regular; font-weight:700; } .issue-jump-divider { width:1px; height:20px; margin:0 2px; background:var(--vf-border); }
.review-batch { margin-bottom:12px; border:1px solid $border-light; border-radius:8px; overflow:hidden; } .review-batch.is-retried { border-color:#f0b429; background:#fffdf4; } .review-batch.is-fallback { border-color:#f2b8b5; background:#fffafa; } .batch-heading { display:flex; justify-content:space-between; align-items:center; gap:12px; padding:10px 12px; background:#f5f8fc; } .is-retried .batch-heading { background:#fff7d6; } .is-fallback .batch-heading { background:#fff1f0; } .batch-heading div { display:flex; align-items:baseline; gap:8px; min-width:0; } .batch-heading span { color:$text-secondary; font-size:12px; } .review-batch :deep(.el-alert) { margin:10px 12px 0; } .batch-columns,.batch-segment { display:grid; grid-template-columns:125px minmax(0, 1fr) minmax(0, 1fr); gap:16px; } .batch-columns { padding:10px 12px; color:$text-secondary; font-size:12px; } .batch-columns span:first-child { grid-column:2; } .batch-segment { padding:12px; border-top:1px solid $border-lighter; line-height:1.65; font-size:13px; } .batch-segment time { color:$text-secondary; font-variant-numeric:tabular-nums; } .batch-segment p { margin:0 0 7px; white-space:pre-wrap; } .batch-segment .source { color:$text-regular; }
.comment-summary { display:grid; grid-template-columns:repeat(2, minmax(0, 1fr)); gap:12px; margin:0 0 14px; } .comment-summary div { padding:10px 12px; border-left:3px solid var(--vf-primary); background:var(--vf-surface-hover); } .comment-summary strong,.comment-summary span { display:block; } .comment-summary span,.comment-time { margin-top:4px; color:$text-secondary; font-size:12px; } .comment-review-section { margin-bottom:18px; } .comment-section-heading { display:flex; align-items:baseline; justify-content:space-between; gap:12px; margin:0 0 8px; } .comment-section-heading span { color:$text-secondary; font-size:12px; } .comment-table { border:1px solid $border-light; } .comment-table strong { display:block; } .comment-table p { margin:6px 0 0; white-space:pre-wrap; line-height:1.55; } .comment-original { color:$text-regular; }
.diagnostic { padding:14px 0; border-bottom:1px solid $border-lighter; } .diagnostic-meta { display:flex; justify-content:space-between; flex-wrap:wrap; gap:6px; } .diagnostic-meta span,.diagnostic-stats { color:$text-secondary; font-size:12px; } .violations { display:flex; flex-wrap:wrap; gap:6px; margin:10px 0; } pre { max-height:360px; overflow:auto; margin:10px 0 0; padding:12px; border-radius:6px; background:#101828; color:#d0d5dd; font-size:12px; line-height:1.55; white-space:pre-wrap; }
.workflow-timeline { padding:8px 4px 0; } .timeline-event { display:flex; align-items:center; gap:8px; } .timeline-event p { margin:6px 0; line-height:1.55; } .timeline-meta { color:$text-secondary; font-size:12px; } .auto-decision { display:grid; grid-template-columns:repeat(2, minmax(0, 1fr)); gap:1px; border:1px solid #cddbef; background:#cddbef; } .auto-decision div,.auto-decision p { margin:0; padding:11px 12px; background:#f7faff; } .auto-decision span,.auto-decision strong { display:block; } .auto-decision span,.section-caption { color:$text-secondary; font-size:12px; } .auto-decision strong { margin-top:4px; } .auto-decision p { grid-column:1 / -1; border-top:1px solid #cddbef; line-height:1.6; } .attempt-list,.runtime-summary,.source-frame-section { margin-top:16px; } .section-caption { margin-bottom:8px; font-weight:700; } .attempt-row { display:grid; grid-template-columns:auto 110px minmax(0, 1fr); gap:8px; align-items:center; padding:8px 0; border-bottom:1px solid $border-lighter; color:$text-regular; font-size:12px; } .attempt-row span:last-child { overflow:hidden; text-overflow:ellipsis; white-space:nowrap; color:$text-secondary; } .runtime-summary { display:flex; align-items:center; flex-wrap:wrap; gap:7px; } .runtime-summary .section-caption { width:100%; } .runtime-summary span { color:$text-secondary; font-size:12px; } .source-frame-grid { display:grid; grid-template-columns:repeat(4, minmax(0, 1fr)); gap:8px; } .source-frame-grid figure { margin:0; min-width:0; } .source-frame-grid :deep(.el-image) { display:block; width:100%; aspect-ratio:16 / 9; background:#e8edf4; cursor:zoom-in; } .source-frame-grid figcaption { margin-top:4px; color:$text-secondary; font-size:11px; font-variant-numeric:tabular-nums; text-align:center; }
.safety-summary { display:flex; align-items:center; justify-content:space-between; gap:12px; margin-bottom:12px; padding:10px 12px; border-left:3px solid #d8a10d; background:#fff9eb; } .safety-summary strong,.safety-summary span { display:block; } .safety-summary span,.safety-risk span { margin-top:4px; color:$text-secondary; font-size:12px; } .safety-video { display:block; width:100%; max-height:440px; margin:0 0 12px; background:#111; } .safety-risk { margin:10px 0; padding:12px; border:1px solid #f0d59a; border-radius:6px; background:#fffdf6; } .safety-risk div,.safety-actions { display:flex; align-items:center; flex-wrap:wrap; gap:8px; } .safety-risk p { margin:8px 0 4px; line-height:1.55; } .safety-actions { margin:10px 0; }
@media (max-width: 760px) { .audit-heading,.audit-filters { align-items:stretch; flex-direction:column; } .audit-filters .el-input,.audit-filters .el-select { max-width:none; width:100%; } .task-summary,.auto-decision { grid-template-columns:repeat(2, minmax(0, 1fr)); } .batch-columns { display:none; } .batch-segment { grid-template-columns:1fr; gap:8px; } .comment-summary { grid-template-columns:1fr; } .source-frame-grid { grid-template-columns:repeat(2, minmax(0, 1fr)); } .attempt-row { grid-template-columns:1fr; gap:4px; } }
</style>
