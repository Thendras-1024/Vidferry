import { computed, nextTick, onUnmounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { agentApi } from '@/api/agent'
import { youtubeApi } from '@/api/youtube'
import { mergeAndSortAgentSessions } from '@/utils/agentSessions'
import { createAgentTypewriter } from '@/utils/agentTypewriter'
import { findAgentProcessBlock, upsertAgentProcessBlock } from '@/utils/agentProcessBlocks'
import { clearUserWorkspaceStorage, removeLegacyWorkspaceStorage, userWorkspaceStorageKey } from '@/utils/userWorkspaceStorage'

const AGENT_MESSAGE_PAGE_SIZE = 12
const AGENT_MESSAGE_MAX_CHARS = 1000
const AGENT_SESSION_ID_KEY = 'agent-session-id'
const AGENT_SESSION_META_KEY = 'agent-session-meta'
const PAGE_TITLES = {
  '/': 'Agent 工作台',
  '/youtube-research': '视频采集与处理',
  '/workflow-settings': '处理配置',
  '/account-management': '账号连接',
  '/agent-settings': 'Agent 设置',
  '/user-management': '用户与安全',
  '/blacklist': '我的黑名单',
  '/material-management': '视频素材',
  '/publish-center': '发布中心',
  '/scheduled-publish-tasks': '自动化任务',
  '/workflow-statistics': '处理统计',
  '/task-center': '任务中心',
  '/about': '关于'
}

const readSessionMeta = userId => {
  try {
    return JSON.parse(localStorage.getItem(userWorkspaceStorageKey(userId, AGENT_SESSION_META_KEY)) || '{}')
  } catch {
    return {}
  }
}

const copyExecutionProcessingOptions = proposal => ({ ...(proposal?.processingOptions || {}) })
const defaultImportGroupAssignments = proposal => Object.fromEntries(
  (proposal?.items || []).map(item => [String(item.id), item.groupId ?? proposal?.groupId ?? null])
)

export function useAgentWorkspace({ route, router }) {
  const agentTypewriter = createAgentTypewriter()
  const agentDrawerVisible = ref(false)
  const agentLoading = ref(false)
  const agentInput = ref('')
  const activeUserId = ref(0)
  const agentSessionId = ref('')
  const agentMessages = ref([])
  const agentMessagesRef = ref(null)
  const agentOlderMessagesLoading = ref(false)
  const agentHasOlderMessages = ref(false)
  const agentMessagesBeforeId = ref(null)
  const agentSessionRestoreLoading = ref(false)
  const agentInputRef = ref(null)
  const agentRetryContext = ref(null)
  const agentVideoContext = ref(null)
  const agentIncludeVideoContext = ref(false)
  const agentVideoSelection = ref([])
  const agentVideoSelectionItems = ref([])
  const agentHistoryVisible = ref(false)
  const agentHistoryLoading = ref(false)
  const agentHistory = ref([])
  const agentHistoryRange = ref([])
  const agentHistorySource = ref('')
  const agentHistoryQuery = ref('')
  const agentFiltersVisible = ref(false)
  const agentCurrentSession = ref(null)
  const agentContextStats = ref(null)
  const agentContextDetailsVisible = ref(false)
  const agentCompaction = ref({ state: 'idle', message: '', startedAt: 0, durationMs: 0 })
  const agentCompactionTick = ref(Date.now())
  const agentSessionMeta = ref({})

  const agentSessionSource = computed(() => agentCurrentSession.value?.source || 'web')
  const agentSessionSourceLabel = computed(() => agentSessionSource.value === 'feishu' ? '手机端' : '本地 Agent')
  const agentSessionReadonly = computed(() => agentSessionSource.value === 'feishu' || Boolean(agentSessionId.value && !agentCurrentSession.value))
  const agentQuickQuestions = [
    '完整流程现在有哪些步骤？',
    '现在待处理的视频有哪些？',
    '已处理但还没发布的视频有哪些？',
    '已发布的视频有哪些？',
    '最近失败的任务是什么原因？',
    '账号状态怎么样？'
  ]
  const workspaceTitle = computed(() => PAGE_TITLES[route.path] || route.meta?.title || route.name || 'Vidferry')
  const currentAgentTitle = computed(() => (
    agentCurrentSession.value?.title || agentSessionMeta.value[agentSessionId.value]?.title || (agentSessionId.value ? '当前对话' : '新对话')
  ))
  const hasPendingAgentApproval = computed(() => agentMessages.value.some(item => item.approvalRequest?.status === 'pending'))
  const isCurrentAgentApproval = message => {
    const pending = [...agentMessages.value].reverse().find(item => item.approvalRequest?.status === 'pending')
    return pending?.id === message?.id
  }
  const sortedAgentHistory = computed(() => mergeAndSortAgentSessions(agentHistory.value, agentSessionMeta.value))
  const agentContextLabel = computed(() => PAGE_TITLES[route.path] || route.meta?.title || route.name || route.path)
  const agentContextUsageLabel = computed(() => {
    const stats = agentContextStats.value
    if (!stats) return '上下文待加载'
    return `上下文 ${formatTokenCount(stats.estimatedInputTokens)} / ${formatTokenCount(stats.contextWindowTokens)}`
  })
  const agentCompactionElapsedSeconds = computed(() => {
    const value = agentCompaction.value
    const elapsed = value.state === 'running' ? Date.now() - value.startedAt : value.durationMs
    void agentCompactionTick.value
    return Math.max(0, Math.ceil(elapsed / 1000))
  })

  let nextMessageId = 1
  let restoredSessionId = ''
  let restoringSessionId = ''
  let restoreSequence = 0
  let agentCompactionTimer = null
  const workflowPollers = new Map()
  let agentInputLimitNotified = false

  const formatTokenCount = value => {
    const amount = Number(value || 0)
    return amount >= 1000 ? `${(amount / 1000).toFixed(amount >= 100000 ? 0 : 1)}k` : String(amount)
  }

  const limitAgentInput = value => {
    const characters = Array.from(String(value || ''))
    if (characters.length <= AGENT_MESSAGE_MAX_CHARS) {
      agentInputLimitNotified = false
      return
    }
    agentInput.value = characters.slice(0, AGENT_MESSAGE_MAX_CHARS).join('')
    if (!agentInputLimitNotified) {
      agentInputLimitNotified = true
      ElMessage.warning(`输入内容不能超过 ${AGENT_MESSAGE_MAX_CHARS} 个字符，已保留前 ${AGENT_MESSAGE_MAX_CHARS} 个字符。`)
    }
  }

  const setAgentCompaction = payload => {
    const running = payload?.state === 'running'
    agentCompaction.value = {
      state: payload?.state || 'idle',
      message: payload?.message || '',
      startedAt: running ? Date.now() : agentCompaction.value.startedAt,
      durationMs: Number(payload?.durationMs || (running ? 0 : agentCompaction.value.durationMs) || 0)
    }
    if (running && !agentCompactionTimer) {
      agentCompactionTimer = window.setInterval(() => { agentCompactionTick.value = Date.now() }, 250)
    }
    if (!running && agentCompactionTimer) {
      window.clearInterval(agentCompactionTimer)
      agentCompactionTimer = null
    }
  }

  const applyAgentVideoSelection = selection => {
    const payload = selection || {}
    agentVideoSelection.value = Array.isArray(payload.videoIds) ? payload.videoIds : []
    agentVideoSelectionItems.value = Array.isArray(payload.items) ? payload.items : []
  }

  const refreshAgentVideoSelection = async () => {
    try {
      const response = await agentApi.getVideoSelection()
      applyAgentVideoSelection(response?.data)
    } catch (error) {
      console.warn('读取 Agent 视频选择失败:', error)
    }
  }

  const refreshAgentSession = async sessionId => {
    if (!sessionId) return
    const [response, selectionResponse] = await Promise.all([
      agentApi.getSession(sessionId),
      agentApi.getVideoSelection().catch(() => null)
    ])
    if (sessionId !== agentSessionId.value || !response?.data) return
    agentCurrentSession.value = response.data
    agentContextStats.value = response.data.contextStats || null
    applyAgentVideoSelection(selectionResponse?.data)
  }

  const currentAgentContext = computed(() => ({
    path: route.path,
    query: route.query,
    pageTitle: PAGE_TITLES[route.path] || route.meta?.title || route.name || route.path,
    videoSelection: agentVideoSelection.value
  }))
  const agentVideoSelectionForCard = () => agentVideoSelection.value

  const scrollAgentMessages = async () => {
    await nextTick()
    if (agentMessagesRef.value) agentMessagesRef.value.scrollTop = agentMessagesRef.value.scrollHeight
  }

  const mapAgentWorkflowTask = (job = {}) => ({
    id: String(job.id || ''),
    videoId: String(job.videoId || ''),
    title: job.title || '',
    status: job.status || 'queued',
    step: job.step || 'queued',
    progress: Number(job.progress || 0),
    message: job.errorReason || job.message || '任务已创建，等待执行',
    errorReason: job.errorReason || '',
    schedule: job.schedule || '',
    publishConfirmationRequired: Boolean(job.publishConfirmationRequired)
  })

  const isAgentWorkflowActive = task => ['queued', 'running', 'waiting_publish'].includes(task?.status)
  const agentWorkflowStatusLabel = task => {
    if (task?.status === 'missing') return '任务记录不存在'
    if (task?.status === 'failed' || task?.status === 'abnormal') return '失败'
    if (task?.status === 'cancelled') return '已取消'
    if (task?.status === 'paused') return '已暂停'
    if (task?.status === 'waiting_confirmation') return '等待确认'
    if (task?.status === 'waiting_publish') return '发布排队中'
    if (task?.status === 'success' && task?.schedule) return '已提交定时发布'
    if (task?.status === 'success') return '已完成'
    if (task?.status === 'queued') return '排队中'
    return '处理中'
  }
  const agentWorkflowStageLabel = task => ({
    queued: '等待执行', download: '下载', subtitle: '字幕处理', analysis: '内容分析', editing: '剪辑处理',
    publish: '发布', publish_confirmation: '发布确认', done: '完成', failed: '失败'
  }[task?.step] || task?.step || '处理中')

  const syncAgentWorkflowRun = (message, run) => {
    if (!run) return
    message.workflowRun = run
    const jobs = (run.steps || []).map(step => step.job).filter(Boolean).map(mapAgentWorkflowTask)
    message.agentTasks = jobs
    const candidateJobs = (run.steps || []).filter(step => step.kind === 'candidate_analysis').map(step => step.job).filter(Boolean)
    if (message.candidateAnalysisProposal && candidateJobs.length) {
      message.candidateAnalysisProposal.analysisJobs = candidateJobs
      const resultByVideoId = new Map(candidateJobs.filter(task => task?.result?.score !== undefined).map(task => [String(task.videoId), task.result]))
      message.candidateAnalysisProposal.items = (message.candidateAnalysisProposal.items || []).map(item => ({ ...item, analysis: resultByVideoId.get(String(item.id)) || item.analysis || null }))
    }
  }

  const refreshAgentWorkflowRun = async message => {
    const runId = message?.workflowRun?.id || message?.workflowRunId
    if (!runId) return false
    try {
      const response = await agentApi.getWorkflowRun(runId)
      if (response?.data) syncAgentWorkflowRun(message, response.data)
    } catch (error) {
      if (error?.response?.status === 404) return false
    }
    return isAgentWorkflowActive(message?.workflowRun)
  }

  const watchAgentWorkflowTasks = message => {
    const key = message?.id
    if (!key || !message?.workflowRun?.id || !isAgentWorkflowActive(message.workflowRun) || workflowPollers.has(key)) return
    workflowPollers.set(key, true)
    const poll = async () => {
      const active = await refreshAgentWorkflowRun(message)
      if (!active) {
        workflowPollers.delete(key)
        return
      }
      workflowPollers.set(key, window.setTimeout(() => { void poll() }, 5000))
    }
    void poll()
  }

  const agentTaskNeedsPublishConfirmation = task => Boolean(
    task?.status === 'waiting_confirmation'
    && task?.step === 'publish_confirmation'
    && task?.publishConfirmationRequired
  )

  const resolveAgentTaskPublishConfirmation = async (message, task, confirmed) => {
    if (!agentTaskNeedsPublishConfirmation(task) || task.confirming) return
    task.confirming = true
    try {
      const response = await youtubeApi.confirmWorkflowPublish(task.id, confirmed)
      const updatedTask = mapAgentWorkflowTask(response?.data || task)
      Object.assign(task, updatedTask)
      if (confirmed) {
        ElMessage.success('已确认内容风险，任务将继续发布')
        watchAgentWorkflowTasks(message)
      } else {
        ElMessage.info('已取消发布，处理后视频已保留到素材库')
      }
    } catch (error) {
      ElMessage.error(error?.response?.data?.msg || error?.message || '处理发布确认失败')
    } finally {
      task.confirming = false
    }
  }

  const workflowControlAction = message => {
    const status = message?.workflowRun?.status
    if (status === 'queued' || status === 'running') return { action: 'pause', label: '暂停' }
    if (status === 'paused') return { action: 'resume', label: '恢复' }
    if (['partial', 'needs_verification', 'failed', 'abnormal', 'cancelled'].includes(status)) return { action: 'retry', label: '重试' }
    return null
  }

  const controlAgentWorkflow = async (message, action) => {
    const runId = message?.workflowRun?.id || message?.workflowRunId
    if (!runId || message?.workflowControlling) return
    message.workflowControlling = action
    try {
      const response = await agentApi.controlWorkflowRun(runId, action)
      if (response?.data) syncAgentWorkflowRun(message, response.data)
      const labels = { cancel: '已请求取消工作流', pause: '已请求暂停工作流', resume: '工作流已恢复', retry: '工作流已重新排队' }
      ElMessage.success(labels[action] || '工作流状态已更新')
      if (action === 'resume' || action === 'retry') watchAgentWorkflowTasks(message)
    } catch (error) {
      ElMessage.error(error?.response?.data?.msg || error?.message || '更新工作流状态失败')
    } finally {
      message.workflowControlling = ''
    }
  }

  const mapAgentHistoryMessage = (message, activeApproval = null) => {
    const importProposal = message.context?.importProposal || null
    const proposalConfirmed = importProposal?.status === 'confirmed'
    const executionProposal = message.context?.executionProposal || null
    const executionConfirmed = executionProposal?.status === 'confirmed'
    const candidateAnalysisProposal = message.context?.candidateAnalysisProposal || null
    const copywritingProposal = message.context?.copywritingProposal || null
    const storedApproval = message.context?.approvalRequest || null
    const approvalRequest = activeApproval
      ? (activeApproval.status === 'pending' && storedApproval?.requestId === activeApproval.requestId ? storedApproval : null)
      : storedApproval
    return {
      id: `history-${message.id}`,
      historyId: Number(message.id),
      role: message.role,
      content: message.content || '',
      context: message.context || {},
      cards: message.context?.cards || [],
      actions: message.context?.actions || [],
      approvalRequest,
      approvalSubmitting: false,
      importProposal,
      selectedCandidateIds: proposalConfirmed ? (importProposal.selectedIds || []) : (importProposal?.items || []).map(item => item.id),
      selectedImportAccountIds: proposalConfirmed ? (importProposal.selectedAccountIds || []) : defaultImportAccountIds(importProposal),
      importGroupAssignments: proposalConfirmed ? (importProposal.groupAssignments || defaultImportGroupAssignments(importProposal)) : defaultImportGroupAssignments(importProposal),
      importScheduledAt: importProposal?.scheduledAt || '',
      importProcessingOptions: { watermarkEnabled: Boolean(importProposal?.processingOptions?.watermarkEnabled), commentBurnEnabled: Boolean(importProposal?.processingOptions?.commentBurnEnabled) },
      imported: proposalConfirmed,
      importResult: proposalConfirmed ? (importProposal.resultMessage || '该确认已完成。') : '',
      candidateAnalysisProposal,
      candidateAnalysisResult: candidateAnalysisProposal?.resultMessage || '',
      workflowRun: message.context?.workflowRun || null,
      workflowRunId: message.context?.workflowRunId || '',
      executionProposal,
      selectedExecutionAccountIds: executionConfirmed ? (executionProposal.selectedAccountIds || []) : defaultExecutionAccountIds(executionProposal),
      executionScheduledAt: executionProposal?.scheduledAt || '',
      executionProcessingOptions: copyExecutionProcessingOptions(executionProposal),
      executed: executionConfirmed,
      executionResult: executionConfirmed ? (executionProposal.resultMessage || '该确认已完成。') : '',
      imported: proposalConfirmed,
      importResult: proposalConfirmed ? (importProposal.resultMessage || '该确认已完成。') : '',
      executionProposal,
      selectedExecutionVideoIds: executionConfirmed ? (executionProposal.selectedIds || []) : (executionProposal?.videoIds || []),
      selectedExecutionAccountIds: executionConfirmed ? (executionProposal.selectedAccountIds || []) : defaultExecutionAccountIds(executionProposal),
      executionScheduledAt: executionProposal?.scheduledAt || '',
      executed: executionConfirmed,
      executionResult: executionConfirmed ? (executionProposal.resultMessage || '该确认已完成。') : '',
      copywritingProposal,
      taskPlan: message.context?.taskPlan || null,
      processBlocks: message.context?.processBlocks || [],
      durationMs: Number(message.context?.durationMs || 0),
      taskPlanVisible: false,
      isStreaming: false,
      isTyping: false,
      agentTasks: [
        ...(importProposal?.workflowJobs || []),
        ...(executionProposal?.workflowJobs || [])
      ].map(mapAgentWorkflowTask)
    }
  }

  const pushAgentMessage = (role, content, options = {}) => {
    const message = { id: nextMessageId++, role, content: String(content || ''), ...options }
    agentMessages.value.push(message)
    void scrollAgentMessages()
    return agentMessages.value[agentMessages.value.length - 1]
  }

  const agentStorageKey = name => userWorkspaceStorageKey(activeUserId.value, name)
  const resetAgentWorkspaceState = ({ preserveVideoSelection = false } = {}) => {
    agentSessionId.value = ''
    restoreSequence += 1
    agentSessionRestoreLoading.value = false
    restoringSessionId = ''
    restoredSessionId = ''
    agentMessages.value = []
    agentOlderMessagesLoading.value = false
    agentHasOlderMessages.value = false
    agentMessagesBeforeId.value = null
    agentRetryContext.value = null
    agentVideoContext.value = null
    agentIncludeVideoContext.value = false
    if (!preserveVideoSelection) applyAgentVideoSelection()
    agentCurrentSession.value = null
    agentContextStats.value = null
    agentContextDetailsVisible.value = false
    setAgentCompaction({ state: 'idle' })
  }
  const activateAgentWorkspace = ownerUserId => {
    const nextUserId = Number(ownerUserId || 0)
    if (!Number.isInteger(nextUserId) || nextUserId <= 0) return
    if (activeUserId.value && activeUserId.value !== nextUserId) clearUserWorkspaceStorage(activeUserId.value)
    removeLegacyWorkspaceStorage()
    activeUserId.value = nextUserId
    clearAgentWorkflowPollers()
    resetAgentWorkspaceState()
    agentSessionId.value = localStorage.getItem(agentStorageKey(AGENT_SESSION_ID_KEY)) || ''
    agentSessionMeta.value = readSessionMeta(nextUserId)
    void refreshAgentVideoSelection()
  }
  const clearAgentWorkspace = () => {
    clearAgentWorkflowPollers()
    if (activeUserId.value) clearUserWorkspaceStorage(activeUserId.value)
    resetAgentWorkspaceState()
    agentSessionMeta.value = {}
    activeUserId.value = 0
  }
  const saveAgentSessionId = sessionId => {
    if (!sessionId) return
    agentSessionId.value = sessionId
    const storageKey = agentStorageKey(AGENT_SESSION_ID_KEY)
    if (storageKey) localStorage.setItem(storageKey, sessionId)
  }

  const restoreAgentMessages = async ({ allowExternal = false } = {}) => {
    const sessionId = agentSessionId.value
    if (!sessionId || restoredSessionId === sessionId || agentLoading.value || (agentSessionRestoreLoading.value && restoringSessionId === sessionId)) return
    const sequence = ++restoreSequence
    restoringSessionId = sessionId
    agentSessionRestoreLoading.value = true
    try {
      const [messagesResponse, sessionResponse, selectionResponse] = await Promise.all([
        agentApi.getMessages(sessionId, AGENT_MESSAGE_PAGE_SIZE),
        agentApi.getSession(sessionId),
        agentApi.getVideoSelection().catch(() => null)
      ])
      if (sequence !== restoreSequence || sessionId !== agentSessionId.value) return
      if (!allowExternal && sessionResponse?.data?.source === 'feishu') {
        newAgentConversation()
        return
      }
      agentCurrentSession.value = sessionResponse?.data || agentCurrentSession.value
      agentContextStats.value = sessionResponse?.data?.contextStats || null
      applyAgentVideoSelection(selectionResponse?.data)
      const activeApproval = sessionResponse?.data?.context?.pendingApproval || null
      agentMessages.value = (messagesResponse?.data?.items || []).map(message => mapAgentHistoryMessage(message, activeApproval))
      agentMessages.value.forEach(watchAgentWorkflowTasks)
      agentHasOlderMessages.value = Boolean(messagesResponse?.data?.hasMore)
      agentMessagesBeforeId.value = messagesResponse?.data?.nextBeforeId || null
      restoredSessionId = sessionId
      await scrollAgentMessages()
    } catch (error) {
      if (sequence === restoreSequence) console.warn('恢复 Agent 会话失败:', error)
    } finally {
      if (sequence === restoreSequence) {
        agentSessionRestoreLoading.value = false
        restoringSessionId = ''
      }
    }
  }

  const loadOlderAgentMessages = async () => {
    const sessionId = agentSessionId.value
    const beforeId = agentMessagesBeforeId.value
    const messageContainer = agentMessagesRef.value
    if (!sessionId || !beforeId || !messageContainer || !agentHasOlderMessages.value || agentOlderMessagesLoading.value || agentLoading.value) return
    const previousHeight = messageContainer.scrollHeight
    agentOlderMessagesLoading.value = true
    try {
      const response = await agentApi.getMessages(sessionId, AGENT_MESSAGE_PAGE_SIZE, beforeId)
      if (sessionId !== agentSessionId.value) return
      const existingIds = new Set(agentMessages.value.map(message => message.historyId).filter(Number.isFinite))
      const activeApproval = agentCurrentSession.value?.context?.pendingApproval || null
      const olderMessages = (response?.data?.items || [])
        .map(message => mapAgentHistoryMessage(message, activeApproval))
        .filter(message => !existingIds.has(message.historyId))
      agentMessages.value = [...olderMessages, ...agentMessages.value]
      olderMessages.forEach(watchAgentWorkflowTasks)
      agentHasOlderMessages.value = Boolean(response?.data?.hasMore)
      agentMessagesBeforeId.value = response?.data?.nextBeforeId || null
    } catch (error) {
      console.warn('加载更早 Agent 消息失败:', error)
      ElMessage.error(error?.message || '加载更早消息失败')
    } finally {
      agentOlderMessagesLoading.value = false
      await nextTick()
      if (sessionId === agentSessionId.value && agentMessagesRef.value) {
        agentMessagesRef.value.scrollTop = Math.max(0, agentMessagesRef.value.scrollHeight - previousHeight)
      }
    }
  }

  const handleAgentMessagesScroll = event => {
    if (event.currentTarget.scrollTop <= 8) void loadOlderAgentMessages()
  }

  const clearAgentWorkflowPollers = () => {
    for (const timer of workflowPollers.values()) {
      if (timer !== true) window.clearTimeout(timer)
    }
    workflowPollers.clear()
  }

  const newAgentConversation = () => {
    clearAgentWorkflowPollers()
    resetAgentWorkspaceState({ preserveVideoSelection: true })
    const storageKey = agentStorageKey(AGENT_SESSION_ID_KEY)
    if (storageKey) localStorage.removeItem(storageKey)
  }

  const startAgentConversation = async () => {
    newAgentConversation()
    if (route.path !== '/') await router.push('/')
    await nextTick()
    agentInputRef.value?.focus()
  }

  const persistAgentSessionMeta = () => {
    const storageKey = agentStorageKey(AGENT_SESSION_META_KEY)
    if (storageKey) localStorage.setItem(storageKey, JSON.stringify(agentSessionMeta.value))
  }

  onUnmounted(() => {
    clearAgentWorkflowPollers()
    if (agentCompactionTimer) window.clearInterval(agentCompactionTimer)
  })
  const updateAgentSessionMeta = (sessionId, changes) => {
    agentSessionMeta.value = { ...agentSessionMeta.value, [sessionId]: { ...agentSessionMeta.value[sessionId], ...changes } }
    persistAgentSessionMeta()
  }

  const sendAgentMessage = async (content = '', extraContext = {}) => {
    const message = String(content || agentInput.value || '').trim()
    if (!message || agentLoading.value || agentSessionReadonly.value || hasPendingAgentApproval.value) return
    if (route.path !== '/') await router.push('/')
    agentInput.value = ''
    agentInputLimitNotified = false
    const context = { ...currentAgentContext.value, ...(content ? {} : agentRetryContext.value || {}), ...extraContext }
    const selectedVideoContext = extraContext.videoContext || (agentVideoContext.value && agentIncludeVideoContext.value ? agentVideoContext.value : null)
    if (selectedVideoContext) context.videoContext = selectedVideoContext
    else delete context.videoContext
    agentRetryContext.value = null
    pushAgentMessage('user', message, { context })
    const responseMessage = pushAgentMessage('assistant', '', { thinking: true, isStreaming: true, isTyping: false, processBlocks: [], durationMs: 0, startedAt: Date.now(), taskPlanVisible: true, statusMessage: '正在理解你的问题', retryMessage: message })
    agentLoading.value = true
    let hasResult = false
    let resultPromise = null
    try {
      await agentApi.chatStream({ message, sessionId: agentSessionId.value, context }, (type, payload) => {
        if (type === 'status') responseMessage.statusMessage = payload.message || '正在思考'
        if (type === 'task_plan') { responseMessage.taskPlan = payload.plan || null; responseMessage.taskPlanVisible = true }
        if (type === 'context_compaction') setAgentCompaction(payload)
        if (type === 'progress_start' && payload.block?.id) {
          responseMessage.thinking = false
          const block = { ...payload.block, content: '', isTyping: false }
          upsertAgentProcessBlock(responseMessage.processBlocks, block)
        }
        if (type === 'progress_delta' && payload.id) {
          const block = findAgentProcessBlock(responseMessage.processBlocks, payload.id)
          if (block) agentTypewriter.enqueue(block, payload.content || '')
        }
        if (type === 'progress_end' && payload.id) {
          const block = findAgentProcessBlock(responseMessage.processBlocks, payload.id)
          if (block) block.isStreaming = false
        }
        if (type === 'trace_step' && payload.block?.id) {
          responseMessage.thinking = false
          upsertAgentProcessBlock(responseMessage.processBlocks, payload.block)
        }
        if (type === 'delta') {
          agentTypewriter.enqueue(responseMessage, payload.content || '')
        }
        if (type === 'result') {
          hasResult = true
          responseMessage.taskPlanVisible = false
          resultPromise = (async () => {
            await Promise.all([
              agentTypewriter.waitForEmpty(responseMessage),
              ...responseMessage.processBlocks.filter(block => block.type === 'text').map(block => agentTypewriter.waitForEmpty(block))
            ])
            responseMessage.thinking = false
            responseMessage.error = false
            agentTypewriter.calibrate(responseMessage, payload.answer || responseMessage.content || '我暂时没有查到结果。')
            responseMessage.processBlocks = payload.processBlocks || responseMessage.processBlocks
            responseMessage.durationMs = Number(payload.durationMs || (Date.now() - responseMessage.startedAt))
          })()
          responseMessage.cards = payload.cards || []
          responseMessage.actions = payload.actions || []
          responseMessage.approvalRequest = payload.approvalRequest || null
          responseMessage.approvalSubmitting = false
          responseMessage.importProposal = payload.importProposal || null
          responseMessage.selectedCandidateIds = (payload.importProposal?.items || []).map(item => item.id)
          responseMessage.selectedImportAccountIds = defaultImportAccountIds(payload.importProposal)
          responseMessage.importGroupAssignments = defaultImportGroupAssignments(payload.importProposal)
          responseMessage.importScheduledAt = payload.importProposal?.scheduledAt || ''
          responseMessage.importProcessingOptions = { watermarkEnabled: Boolean(payload.importProposal?.processingOptions?.watermarkEnabled), commentBurnEnabled: Boolean(payload.importProposal?.processingOptions?.commentBurnEnabled) }
          responseMessage.candidateAnalysisProposal = payload.candidateAnalysisProposal || null
          responseMessage.candidateAnalysisResult = ''
          responseMessage.workflowRun = null
          responseMessage.workflowRunId = ''
          responseMessage.agentTasks = []
          responseMessage.executionProposal = payload.executionProposal || null
          responseMessage.selectedExecutionAccountIds = defaultExecutionAccountIds(payload.executionProposal)
          responseMessage.executionScheduledAt = ''
          responseMessage.executionProcessingOptions = copyExecutionProcessingOptions(payload.executionProposal)
          responseMessage.agentTasks = []
          responseMessage.executionProposal = payload.executionProposal || null
          responseMessage.selectedExecutionVideoIds = payload.executionProposal?.videoIds || []
          responseMessage.selectedExecutionAccountIds = defaultExecutionAccountIds(payload.executionProposal)
          responseMessage.executionScheduledAt = ''
          responseMessage.copywritingProposal = payload.copywritingProposal || null
          responseMessage.taskPlan = payload.taskPlan || responseMessage.taskPlan || null
          saveAgentSessionId(payload.sessionId)
          agentCurrentSession.value = {
            ...(agentCurrentSession.value || {}),
            id: payload.sessionId,
            source: 'web',
            context: {
              ...(agentCurrentSession.value?.context || {}),
              pendingApproval: payload.approvalRequest || null
            }
          }
          watchAgentWorkflowTasks(responseMessage)
        }
        if (type === 'error') throw new Error(payload.message || 'Agent 暂时不可用')
        void scrollAgentMessages()
      })
      if (resultPromise) await resultPromise
      if (!hasResult) throw new Error('Agent 响应中断，请重试。')
    } catch (error) {
      agentTypewriter.cancel(responseMessage)
      responseMessage.processBlocks.filter(block => block.type === 'text').forEach(block => agentTypewriter.cancel(block))
      responseMessage.thinking = false
      responseMessage.error = true
      responseMessage.taskPlanVisible = false
      responseMessage.content = error.message || 'Agent 暂时不可用，请稍后再试。'
      ElMessage.error(error.message || 'Agent 暂时不可用')
    } finally {
      agentLoading.value = false
      void loadAgentHistory()
      void refreshAgentSession(agentSessionId.value)
      window.setTimeout(() => { void refreshAgentSession(agentSessionId.value) }, 1200)
    }
  }

  const selectAgentVideoCard = async videoContext => {
    if (!videoContext?.videoId || agentLoading.value || agentSessionReadonly.value) return
    agentVideoContext.value = videoContext
    agentIncludeVideoContext.value = true
    await sendAgentMessage(`查看视频“${videoContext.title || videoContext.videoId}”的完整信息和待发布稿。`, { videoContext })
  }

  const updateAgentVideoSelection = async videoIds => {
    if (agentLoading.value) return
    const normalized = [...new Set((videoIds || []).map(item => String(item || '').trim()).filter(Boolean))]
    try {
      const response = await agentApi.updateVideoSelection(normalized)
      applyAgentVideoSelection(response?.data || { videoIds: normalized })
      agentMessages.value.forEach(message => {
        const proposal = message.copywritingProposal
        if (proposal && ['selecting_video', 'ready'].includes(proposal.status)) {
          proposal.status = 'expired'
          proposal.resultMessage = '视频选择已变更，请重新生成文案提案。'
        }
      })
    } catch (error) {
      ElMessage.error(error?.message || '保存视频选择失败')
    }
  }

  const clearAgentVideoSelection = () => updateAgentVideoSelection([])
  const removeAgentVideoSelection = videoId => updateAgentVideoSelection(
    agentVideoSelection.value.filter(item => item !== videoId)
  )

  const loadAgentVideoStatusCardPage = async (message, card, page) => {
    if (!message || !card?.cardId || !agentSessionId.value || agentLoading.value) return
    try {
      const response = await agentApi.getVideoStatusCardPage(card.cardId, { sessionId: agentSessionId.value, page })
      const nextCard = response?.data
      if (!nextCard) return
      message.cards = (message.cards || []).map(item => item.cardId === card.cardId ? nextCard : item)
    } catch (error) {
      ElMessage.error(error?.message || '加载视频状态卡失败')
    }
  }

  const showAgentMessageTools = message => Boolean(message?.content && (message.role === 'user' || (message.role === 'assistant' && !message.thinking && !message.error && !message.isStreaming && !message.isTyping)))
  const copyAgentMessage = async message => {
    try {
      await navigator.clipboard.writeText(message.content)
      ElMessage.success('已复制')
    } catch {
      ElMessage.error('复制失败')
    }
  }

  const loadAgentHistory = async () => {
    agentHistoryLoading.value = true
    try {
      const [from = '', to = ''] = agentHistoryRange.value || []
      const response = await agentApi.getSessions({ page: 1, pageSize: 50, from, to, source: agentHistorySource.value, q: agentHistoryQuery.value.trim() })
      agentHistory.value = response?.data?.items || []
    } catch (error) {
      console.warn('读取 Agent 历史会话失败:', error)
    } finally {
      agentHistoryLoading.value = false
    }
  }

  const openAgentHistory = async () => {
    agentHistoryVisible.value = true
    await loadAgentHistory()
  }
  const openAgentWorkbench = async () => Promise.all([restoreAgentMessages(), loadAgentHistory()])
  const selectAgentSession = async session => {
    if (!session?.id || agentLoading.value) return
    saveAgentSessionId(session.id)
    agentCurrentSession.value = session
    agentContextStats.value = session.contextStats || null
    restoredSessionId = ''
    agentMessages.value = []
    agentOlderMessagesLoading.value = false
    agentHasOlderMessages.value = false
    agentMessagesBeforeId.value = null
    agentRetryContext.value = null
    agentVideoContext.value = null
    agentIncludeVideoContext.value = false
    await refreshAgentVideoSelection()
    if (route.path !== '/') await router.push('/')
    await restoreAgentMessages({ allowExternal: true })
  }

  const compactCurrentAgentSession = async () => {
    const sessionId = agentSessionId.value
    if (!sessionId || agentLoading.value || agentSessionReadonly.value) return
    try {
      await agentApi.compactSessionStream(sessionId, (type, payload) => {
        if (type === 'context_compaction') setAgentCompaction(payload)
        if (type === 'error') throw new Error(payload.message || '压缩失败')
      })
      await refreshAgentSession(sessionId)
    } catch (error) {
      setAgentCompaction({ state: 'failed', message: error.message || '压缩失败' })
      ElMessage.error(error.message || '压缩会话失败')
    }
  }

  const removeAgentSession = async session => {
    if (!session?.id || agentLoading.value) return
    try {
      await ElMessageBox.confirm(`删除“${session.title || session.preview || '该会话'}”后，消息和会话摘要将无法恢复。`, '确认删除会话', { confirmButtonText: '删除', cancelButtonText: '取消', type: 'warning' })
      await agentApi.deleteSession(session.id)
      if (session.id === agentSessionId.value) newAgentConversation()
      await loadAgentHistory()
      ElMessage.success('会话已删除')
    } catch (error) {
      if (error !== 'cancel' && error !== 'close') ElMessage.error(error?.message || '删除会话失败')
    }
  }

  const handleAgentSessionCommand = async (command, session) => {
    if (!session?.id) return
    if (command === 'pin' || command === 'unpin') {
      updateAgentSessionMeta(session.id, { isPinned: command === 'pin', pinnedAt: command === 'pin' ? new Date().toISOString() : null })
      return
    }
    if (command === 'rename') {
      try {
        const { value } = await ElMessageBox.prompt('输入会话名称', '重命名会话', { inputValue: session.title || session.preview || '', inputPattern: /\S/, inputErrorMessage: '会话名称不能为空', inputValidator: value => String(value || '').trim().length <= 40 || '会话名称不能超过 40 个字符', confirmButtonText: '保存', cancelButtonText: '取消' })
        const title = String(value || '').trim()
        updateAgentSessionMeta(session.id, { title })
        if (agentCurrentSession.value?.id === session.id) agentCurrentSession.value = { ...agentCurrentSession.value, title }
      } catch (error) {
        if (error !== 'cancel' && error !== 'close') ElMessage.error('重命名会话失败')
      }
      return
    }
    if (command === 'delete') await removeAgentSession(session)
  }

  const prepareAgentRetry = async message => {
    if (agentLoading.value || !message?.content) return
    agentInput.value = message.content
    agentRetryContext.value = message.context || {}
    await nextTick()
    agentInputRef.value?.focus()
  }
  const handleAgentInputKeydown = event => {
    if (event.key !== 'Enter' || event.isComposing || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return
    event.preventDefault()
    void sendAgentMessage()
  }
  const confirmAgentAction = async action => {
    if (action?.type === 'ask' && action.message) {
      await sendAgentMessage(action.message, { selectedAgentAction: action.label || '' })
      return
    }
    if (action?.type !== 'navigate' || !['/youtube-research', '/account-management'].includes(action.path)) return
    try {
      await ElMessageBox.confirm(`将打开“${action.label}”。`, '确认查看', { confirmButtonText: '打开', cancelButtonText: '取消', type: 'info' })
      await router.push({ path: action.path, query: action.query || {} })
      agentDrawerVisible.value = false
    } catch (_) {
      // 用户取消导航不需要提示。
    }
  }

  const resolveAgentApproval = async (message, selection) => {
    const request = message?.approvalRequest
    if (!request?.requestId || request.status !== 'pending' || message.approvalSubmitting || !agentSessionId.value) return
    message.approvalSubmitting = true
    try {
      const response = await agentApi.resolveApproval(request.requestId, {
        sessionId: agentSessionId.value,
        choice: selection?.choice || '',
        input: selection?.input || ''
      })
      const data = response?.data || {}
      message.approvalRequest = { ...request, status: 'resolved' }
      agentCurrentSession.value = {
        ...(agentCurrentSession.value || { id: agentSessionId.value, source: 'web' }),
        context: {
          ...(agentCurrentSession.value?.context || {}),
          pendingApproval: { ...request, status: 'resolved' }
        }
      }
      if (data.shouldResume !== false) {
        await sendAgentMessage(data.resumeMessage || '继续执行刚才的任务', {
          approvalResolution: {
            requestId: request.requestId,
            choice: data.choice,
            value: data.value
          }
        })
      }
    } catch (error) {
      const messageText = error?.response?.data?.msg || error?.message || ''
      if (/审批请求已处理|审批请求已失效/.test(messageText)) {
        message.approvalRequest = { ...request, status: 'resolved' }
        agentCurrentSession.value = {
          ...(agentCurrentSession.value || { id: agentSessionId.value, source: 'web' }),
          context: {
            ...(agentCurrentSession.value?.context || {}),
            pendingApproval: { ...request, status: 'resolved' }
          }
        }
        restoredSessionId = ''
        await restoreAgentMessages()
      } else {
        ElMessage.error(messageText || '审批处理失败')
      }
    } finally {
      message.approvalSubmitting = false
    }
  }

  const defaultImportAccountIds = proposal => {
    const hints = new Set(proposal?.platformHints || [])
    const publishedPlatforms = new Set(proposal?.publishedPlatformTypes || [])
    const selectedPlatforms = new Set()
    return (proposal?.availableAccounts || []).reduce((ids, account) => {
      if (!hints.has(account.platformType) || publishedPlatforms.has(account.platformType) || selectedPlatforms.has(account.platformType)) return ids
      selectedPlatforms.add(account.platformType)
      ids.push(account.id)
      return ids
    }, [])
  }

  const importTargets = message => {
    const selectedIds = new Set((message?.selectedImportAccountIds || []).map(Number))
    return (message?.importProposal?.availableAccounts || [])
      .filter(account => selectedIds.has(Number(account.id)))
      .map(account => ({ platformType: account.platformType, accountId: account.id }))
  }

  const normalizeImportAccountSelection = message => {
    const accounts = new Map((message?.importProposal?.availableAccounts || []).map(account => [Number(account.id), account]))
    const selectedPlatforms = new Set()
    message.selectedImportAccountIds = (message.selectedImportAccountIds || []).slice().reverse().filter(accountId => {
      const account = accounts.get(Number(accountId))
      if (!account || selectedPlatforms.has(account.platformType)) return false
      selectedPlatforms.add(account.platformType)
      return true
    }).reverse()
  }

  const canConfirmAgentImport = message => {
    const proposal = message?.importProposal
    if (!proposal?.proposalId || proposal.status !== 'pending' || message.importing || message.imported || !(message.selectedCandidateIds || []).length) return false
    if (proposal.requiresTargets && importTargets(message).length === 0) return false
    return !proposal.requiresSchedule || Boolean(message.importScheduledAt)
  }

  const confirmAgentImport = async message => {
    const proposal = message?.importProposal
    const selectedIds = message?.selectedCandidateIds || []
    const targets = importTargets(message)
    if (!canConfirmAgentImport(message) || !agentSessionId.value) return
    const actionText = ['workflow_publish', 'workflow_publish_scheduled'].includes(proposal?.requestedAction)
      ? `创建下载、处理和${proposal?.requiresSchedule ? `定时发布（${message.importScheduledAt}）` : '发布'}任务，目标为 ${targets.length} 个平台账号`
      : proposal?.requestedAction === 'workflow_process' ? '创建下载和处理任务' : proposal?.requestedAction === 'download' ? '创建下载任务' : '仅存入线索列表'
    try {
      await ElMessageBox.confirm(`将 ${selectedIds.length} 个候选视频存入线索列表，并${actionText}。`, '确认执行', { confirmButtonText: '确认执行', cancelButtonText: '取消', type: 'warning' })
    } catch {
      return
    }
    message.importing = true
    try {
      const response = await agentApi.confirmImportProposal(proposal.proposalId, {
        sessionId: agentSessionId.value,
        selectedIds,
        groupAssignments: selectedIds.map(candidateId => ({ candidateId, groupId: message.importGroupAssignments?.[candidateId] ?? proposal.groupId ?? null })),
        targets,
        scheduledAt: message.importScheduledAt || '',
        processingOptions: proposal.requiresProcessingOptions ? message.importProcessingOptions : undefined
      })
      const data = response?.data || {}
      message.imported = true
      proposal.status = 'confirmed'
      message.importResult = `已导入 ${data.createdCount || 0} 个线索，重复 ${data.duplicateCount || 0} 个${data.failedCount ? `，拦截或失败 ${data.failedCount} 个` : ''}。`
      completeAgentTaskPlan(message, message.importResult)
      message.agentTasks = [...(data.downloadJobs || []), ...(data.workflowJobs || [])].map(mapAgentWorkflowTask)
      syncAgentWorkflowRun(message, data.workflowRun || null)
      message.workflowRunId = data.workflowRun?.id || ''
      watchAgentWorkflowTasks(message)
      ElMessage.success(message.importResult)
      window.dispatchEvent(new CustomEvent('vidferry:youtube-leads-imported'))
    } catch (error) {
      if ((error?.message || '').includes('已失效')) proposal.status = 'expired'
      message.importResult = error?.message || '导入线索失败'
      ElMessage.error(message.importResult)
    } finally {
      message.importing = false
    }
  }

  const canConfirmCandidateAnalysis = message => {
    const proposal = message?.candidateAnalysisProposal
    const selected = message?.selectedCandidateIds || []
    return Boolean(proposal?.proposalId) && proposal.status === 'pending' && !message.analyzingCandidates && selected.length > 0 && selected.length <= Number(proposal.maxItems || 3)
  }

  const confirmCandidateAnalysis = async message => {
    const proposal = message?.candidateAnalysisProposal
    const selectedIds = message?.selectedCandidateIds || []
    if (!canConfirmCandidateAnalysis(message) || !agentSessionId.value) return
    try {
      await ElMessageBox.confirm(`将仅下载 ${selectedIds.length} 条候选的临时音频并转写分析；不会导入、下载完整视频、处理或发布。`, '确认深度分析', { confirmButtonText: '确认分析', cancelButtonText: '取消', type: 'warning' })
    } catch {
      return
    }
    message.analyzingCandidates = true
    try {
      const response = await agentApi.confirmCandidateAnalysisProposal(proposal.proposalId, {
        sessionId: agentSessionId.value,
        selectedIds
      })
      const data = response?.data || {}
      proposal.status = 'submitted'
      proposal.analysisJobs = data.analysisJobs || []
      syncAgentWorkflowRun(message, data.workflowRun || null)
      message.workflowRunId = data.workflowRun?.id || ''
      message.candidateAnalysisResult = data.message || '候选音频深度分析任务已创建。'
      watchAgentWorkflowTasks(message)
      ElMessage.success(message.candidateAnalysisResult)
    } catch (error) {
      if ((error?.message || '').includes('已失效')) proposal.status = 'expired'
      message.candidateAnalysisResult = error?.message || '候选音频深度分析提交失败'
      ElMessage.error(message.candidateAnalysisResult)
    } finally {
      message.analyzingCandidates = false
    }
  }

  const defaultExecutionAccountIds = proposal => {
    const hints = new Set(proposal?.platformHints || [])
    const selectedPlatforms = new Set()
    return (proposal?.availableAccounts || []).reduce((ids, account) => {
      if (!hints.has(account.platformType) || selectedPlatforms.has(account.platformType)) return ids
      selectedPlatforms.add(account.platformType)
      ids.push(account.id)
      return ids
    }, [])
  }

  const executionTargets = message => {
    const selectedIds = new Set((message?.selectedExecutionAccountIds || []).map(Number))
    return (message?.executionProposal?.availableAccounts || [])
      .filter(account => selectedIds.has(Number(account.id)))
      .map(account => ({ platformType: account.platformType, accountId: account.id }))
  }

  const normalizeExecutionAccountSelection = message => {
    const accounts = new Map((message?.executionProposal?.availableAccounts || []).map(account => [Number(account.id), account]))
    const publishedPlatforms = new Set(message?.executionProposal?.publishedPlatformTypes || [])
    const selectedPlatforms = new Set()
    message.selectedExecutionAccountIds = (message.selectedExecutionAccountIds || []).slice().reverse().filter(accountId => {
      const account = accounts.get(Number(accountId))
      if (!account || publishedPlatforms.has(account.platformType) || selectedPlatforms.has(account.platformType)) return false
      selectedPlatforms.add(account.platformType)
      return true
    }).reverse()
  }

  const canConfirmAgentExecution = message => {
    const proposal = message?.executionProposal
    if (!proposal?.proposalId || proposal.status !== 'pending' || message.executing || message.executed || !(message.selectedExecutionVideoIds || []).length) return false
    if (proposal.requiresTargets && executionTargets(message).length === 0) return false
    return !proposal.requiresSchedule || Boolean(message.executionScheduledAt)
  }

  const confirmAgentExecution = async message => {
    const proposal = message?.executionProposal
    if (!canConfirmAgentExecution(message) || !agentSessionId.value) return
    message.executing = true
    try {
      const response = await agentApi.confirmExecutionProposal(proposal.proposalId, {
        sessionId: agentSessionId.value,
        videoIds: message.selectedExecutionVideoIds,
        targets: executionTargets(message),
        scheduledAt: message.executionScheduledAt || '',
        processingOptions: proposal.requiresProcessingOptions ? message.executionProcessingOptions : undefined
      })
      message.executed = true
      proposal.status = 'confirmed'
      if (proposal.requiresProcessingOptions && response?.data?.processingOptions) {
        message.executionProcessingOptions = copyExecutionProcessingOptions(response.data)
        proposal.processingOptions = copyExecutionProcessingOptions(response.data)
      }
      message.executionResult = response?.data?.message || `${proposal.actionLabel}任务已创建。`
      completeAgentTaskPlan(message, message.executionResult)
      const jobs = response?.data?.jobs || (response?.data?.job ? [response.data.job] : [])
      syncAgentWorkflowRun(message, response?.data?.workflowRun || null)
      message.workflowRunId = response?.data?.workflowRun?.id || ''
      if (jobs.length) {
        message.agentTasks = jobs.map(mapAgentWorkflowTask)
        watchAgentWorkflowTasks(message)
      }
      ElMessage.success(message.executionResult)
      try {
        await agentApi.updateVideoSelection([])
        applyAgentVideoSelection()
      } catch (error) {
        console.warn('清空 Agent 视频选择失败 :', error)
        ElMessage.warning('任务已创建，但视频选择未能同步清空，请稍后重试。')
      }
    } catch (error) {
      if ((error?.message || '').includes('已失效')) proposal.status = 'expired'
      message.executionResult = error?.message || '执行提案失败'
      ElMessage.error(message.executionResult)
    } finally {
      message.executing = false
    }
  }

  const handleAskAgentEvent = async event => {
    const detail = event?.detail || {}
    agentVideoContext.value = detail.videoContext || null
    agentIncludeVideoContext.value = Boolean(agentVideoContext.value)
    if (route.path !== '/') await router.push('/')
    await nextTick()
    if (detail.message) {
      await sendAgentMessage(detail.message, { selectedAgentAction: detail.selectedAgentAction || '' })
      return
    }
    agentInputRef.value?.focus()
  }

  const updateAgentCopywritingProposal = (message, proposal) => {
    if (!message || !proposal) return
    message.copywritingProposal = proposal
    updateCopywritingTaskPlan(message, proposal)
  }

  const handleAgentCopywritingSaved = (message, result) => {
    if (message && result?.proposal) updateAgentCopywritingProposal(message, result.proposal)
    if (result?.videoId) {
      window.dispatchEvent(new CustomEvent('vidferry:youtube-publish-draft-updated', {
        detail: { videoId: result.videoId }
      }))
    }
  }

  const updateCopywritingTaskPlan = (message, proposal) => {
    const plan = message?.taskPlan
    if (!plan || plan.kind !== 'copywriting') return
    const completed = proposal.status === 'confirmed'
      ? new Set(['understand', 'select_video', 'load_video', 'generate_drafts', 'save_draft'])
      : proposal.status === 'ready'
        ? new Set(['understand', 'select_video', 'load_video', 'generate_drafts'])
        : new Set(['understand'])
    const waitingId = proposal.status === 'selecting_video'
      ? 'select_video'
      : proposal.status === 'ready'
        ? 'save_draft'
        : ''
    plan.steps = (plan.steps || []).map(step => ({
      ...step,
      status: completed.has(step.id) ? 'completed' : step.id === waitingId ? 'waiting_user' : 'pending'
    }))
    plan.status = proposal.status === 'confirmed' ? 'completed' : waitingId ? 'waiting_user' : plan.status
    plan.waitingFor = proposal.status === 'selecting_video'
      ? 'video_selection'
      : proposal.status === 'ready'
        ? 'copywriting_selection'
        : ''
  }

  const completeAgentTaskPlan = (message, detail) => {
    const plan = message?.taskPlan
    if (!plan) return
    plan.steps = (plan.steps || []).map(step => ({ ...step, status: 'completed', detail: step.detail || detail || '' }))
    plan.status = 'completed'
    plan.waitingFor = ''
  }

  return {
    agentDrawerVisible, agentLoading, agentInput, agentSessionId, agentMessages, agentMessagesRef,
    agentOlderMessagesLoading, agentHasOlderMessages, agentMessagesBeforeId, agentSessionRestoreLoading,
    agentInputRef, agentRetryContext, agentVideoContext, agentIncludeVideoContext, agentVideoSelection, agentVideoSelectionItems, agentHistoryVisible,
    agentHistoryLoading, agentHistory, agentHistoryRange, agentHistorySource, agentHistoryQuery,
    agentFiltersVisible, agentCurrentSession, agentContextStats, agentContextDetailsVisible, agentCompaction, agentContextUsageLabel, agentCompactionElapsedSeconds, agentSessionSource, agentSessionSourceLabel, agentSessionReadonly,
    agentQuickQuestions, workspaceTitle, currentAgentTitle, hasPendingAgentApproval, isCurrentAgentApproval, sortedAgentHistory, agentContextLabel, currentAgentContext, agentVideoSelectionForCard,
    scrollAgentMessages, loadOlderAgentMessages, handleAgentMessagesScroll, newAgentConversation, startAgentConversation, activateAgentWorkspace, clearAgentWorkspace,
    sendAgentMessage, limitAgentInput, selectAgentVideoCard, updateAgentVideoSelection, removeAgentVideoSelection, clearAgentVideoSelection, loadAgentVideoStatusCardPage, showAgentMessageTools, copyAgentMessage, loadAgentHistory, openAgentHistory, openAgentWorkbench,
    selectAgentSession, compactCurrentAgentSession, handleAgentSessionCommand, removeAgentSession, prepareAgentRetry, handleAgentInputKeydown,
    confirmAgentAction, resolveAgentApproval, handleAskAgentEvent,
    normalizeImportAccountSelection, canConfirmAgentImport, confirmAgentImport,
    canConfirmCandidateAnalysis, confirmCandidateAnalysis,
    normalizeExecutionAccountSelection, canConfirmAgentExecution, confirmAgentExecution,
    agentWorkflowStatusLabel, agentWorkflowStageLabel,
    workflowControlAction, controlAgentWorkflow,
    agentTaskNeedsPublishConfirmation, resolveAgentTaskPublishConfirmation,
    updateAgentCopywritingProposal, handleAgentCopywritingSaved
  }
}
