import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import { ElNotification } from 'element-plus'
import { notificationApi } from '@/api/notification'

const shownLlmCapabilityWarnings = new Set()
const REFRESH_DEDUPE_MS = 1000

export const useNotificationStore = defineStore('notification', () => {
  const messages = ref([])
  const historyMessages = ref([])
  const summary = ref({ activeCount: 0, unreadCount: 0, badgeCount: 0 })
  const loading = ref(false)
  const historyLoaded = ref(false)
  const pendingUpdates = new Map()
  let stateVersion = 0
  let refreshPromise = null
  let refreshIncludesHistory = false
  let refreshStartedAt = 0
  let refreshStartedVersion = -1
  let queuedRefreshPromise = null
  let queuedIncludeHistory = false

  const activeMessages = computed(() => messages.value.filter(message => message.status === 'active'))
  const acknowledgedMessages = computed(() => messages.value.filter(message => message.status === 'acknowledged'))
  const visibleMessages = computed(() => [...activeMessages.value, ...acknowledgedMessages.value])
  const unreadCount = computed(() => Number(summary.value.unreadCount || 0))
  const badgeCount = computed(() => Number(summary.value.badgeCount || 0))
  const hasUnread = computed(() => unreadCount.value > 0)

  const updateSummary = ({ active = 0, unread = 0 }) => {
    const nextUnreadCount = Math.max(0, Number(summary.value.unreadCount || 0) + unread)
    summary.value = {
      ...summary.value,
      activeCount: Math.max(0, Number(summary.value.activeCount || 0) + active),
      unreadCount: nextUnreadCount,
      badgeCount: Math.min(nextUnreadCount, 9),
    }
  }

  const applyMessages = (active, history, includeHistory) => {
    messages.value = active?.data?.items || []
    summary.value = active?.data?.summary || summary.value
    messages.value
      .filter(message => message.type === 'llm-thinking-enabled' && !message.acknowledgedAt)
      .forEach(message => {
        if (shownLlmCapabilityWarnings.has(message.aggregateKey)) return
        shownLlmCapabilityWarnings.add(message.aggregateKey)
        ElNotification({ title: message.title, message: message.content, type: 'warning', duration: 3000, position: 'top-right' })
      })
    if (includeHistory) {
      historyMessages.value = history?.data?.items || []
      historyLoaded.value = true
    }
  }

  const mergeMessageResponse = (collection, id, updated) => {
    if (!updated) return false
    const index = collection.value.findIndex(message => message.id === id)
    if (index < 0) return false
    collection.value.splice(index, 1, updated)
    return true
  }

  const refresh = async ({ includeHistory = false } = {}) => {
    if (refreshPromise) {
      if (refreshStartedVersion === stateVersion && (!includeHistory || refreshIncludesHistory)) return refreshPromise
      queuedIncludeHistory ||= includeHistory
      if (!queuedRefreshPromise) {
        queuedRefreshPromise = refreshPromise.catch(() => {}).then(() => {
          const nextIncludeHistory = queuedIncludeHistory
          queuedIncludeHistory = false
          queuedRefreshPromise = null
          return refresh({ includeHistory: nextIncludeHistory })
        })
      }
      return queuedRefreshPromise
    }

    if (
      Date.now() - refreshStartedAt < REFRESH_DEDUPE_MS
      && refreshStartedVersion === stateVersion
      && (!includeHistory || refreshIncludesHistory)
    ) return

    const requestVersion = stateVersion
    refreshIncludesHistory = includeHistory
    refreshStartedAt = Date.now()
    refreshStartedVersion = requestVersion
    loading.value = true
    refreshPromise = (async () => {
      const active = await notificationApi.list({ state: 'active', page: 1, pageSize: 50 })
      const history = includeHistory
        ? await notificationApi.list({ state: 'history', page: 1, pageSize: 50 })
        : null
      if (requestVersion === stateVersion && pendingUpdates.size === 0) {
        applyMessages(active, history, includeHistory)
      }
    })().finally(() => {
      refreshPromise = null
      loading.value = false
    })
    return refreshPromise
  }

  const refreshSummary = async () => {
    const requestVersion = stateVersion
    const response = await notificationApi.summary()
    if (requestVersion === stateVersion && pendingUpdates.size === 0) {
      summary.value = response?.data || summary.value
    }
  }

  const updateState = async (id, state) => {
    if (pendingUpdates.has(id)) return
    const activeIndex = messages.value.findIndex(message => message.id === id)
    const historyIndex = activeIndex < 0 ? historyMessages.value.findIndex(message => message.id === id) : -1
    const collection = activeIndex >= 0 ? messages : historyMessages
    const index = activeIndex >= 0 ? activeIndex : historyIndex
    const previous = index >= 0 ? collection.value[index] : null
    if (!previous) return
    if (state === 'acknowledged' && previous.status !== 'active') return
    if (state === 'resolved' && previous.status === 'resolved') return
    const isHistoryItem = collection === historyMessages
    const wasActive = previous?.status === 'active'
    const wasUnread = wasActive && !previous?.acknowledgedAt
    const token = Symbol(state)
    const now = new Date().toISOString()
    pendingUpdates.set(id, token)
    stateVersion += 1

    if (state === 'acknowledged' && previous) {
      collection.value.splice(index, 1, { ...previous, status: state, acknowledgedAt: now, updatedAt: now })
    } else if (state === 'resolved' && previous) {
      if (isHistoryItem) collection.value.splice(index, 1, { ...previous, status: state, updatedAt: now })
      else collection.value.splice(index, 1)
    }
    updateSummary({ active: wasActive ? -1 : 0, unread: wasUnread ? -1 : 0 })

    const rollback = () => {
      if (pendingUpdates.get(id) !== token) return
      pendingUpdates.delete(id)
      stateVersion += 1
      if (!collection.value.some(message => message.id === id)) {
        collection.value.splice(Math.min(index, collection.value.length), 0, previous)
      } else {
        const currentIndex = collection.value.findIndex(message => message.id === id)
        if (currentIndex >= 0) collection.value.splice(currentIndex, 1, previous)
      }
      updateSummary({ active: wasActive ? 1 : 0, unread: wasUnread ? 1 : 0 })
    }

    let response
    try {
      response = await notificationApi.update(id, { state })
    } catch (error) {
      rollback()
      throw error
    }

    if (pendingUpdates.get(id) !== token) return response
    pendingUpdates.delete(id)
    stateVersion += 1
    const updated = response?.data
    if (state === 'acknowledged') {
      mergeMessageResponse(collection, id, updated)
    } else if (state === 'resolved' && updated && !isHistoryItem && historyLoaded.value) {
      if (!mergeMessageResponse(historyMessages, id, updated)) historyMessages.value.unshift(updated)
    }
    await refresh({ includeHistory: historyLoaded.value }).catch(() => {})
    return response
  }

  const acknowledgeMessage = (id) => updateState(id, 'acknowledged')
  const resolveMessage = (id) => updateState(id, 'resolved')

  // 兼容现有页面调用：通知来源已迁移到后端对账，前端仅请求最新投影。
  const refreshFromSource = () => refresh()

  const addDirectPublishFailureMessage = async (payload) => {
    await notificationApi.createDirectPublishFailure(payload)
    await refresh()
  }

  const resetUserWorkspace = () => {
    stateVersion += 1
    pendingUpdates.clear()
    messages.value = []
    historyMessages.value = []
    summary.value = { activeCount: 0, unreadCount: 0, badgeCount: 0 }
    historyLoaded.value = false
  }

  return {
    messages,
    historyMessages,
    summary,
    loading,
    historyLoaded,
    activeMessages,
    acknowledgedMessages,
    visibleMessages,
    unreadCount,
    badgeCount,
    hasUnread,
    refresh,
    refreshSummary,
    acknowledgeMessage,
    resolveMessage,
    syncAccountAbnormalMessages: refreshFromSource,
    syncWorkflowActionMessages: refreshFromSource,
    syncPublishConfirmationMessages: refreshFromSource,
    syncLlmUnavailableMessage: refreshFromSource,
    syncRuntimeConfigMessages: refreshFromSource,
    addWorkflowFailureMessage: refreshFromSource,
    addPublishUploadPausedMessage: refreshFromSource,
    addWorkflowAbnormalMessage: refreshFromSource,
    addSearchFailureMessage: refreshFromSource,
    addDirectPublishFailureMessage,
    resetUserWorkspace,
  }
})
