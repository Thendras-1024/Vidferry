import request from '@/utils/request'

const configuredApiBaseUrl = import.meta.env.VITE_API_BASE_URL
const apiBaseUrl = configuredApiBaseUrl && configuredApiBaseUrl !== '/'
  ? configuredApiBaseUrl.replace(/\/$/, '')
  : (import.meta.env.DEV ? '/api' : '')

export const youtubeApi = {
  search(params = {}) {
    return request.get('/youtube/search', { params })
  },

  createSearchJob(data) {
    return request.post('/youtube/search/jobs', data)
  },

  getSearchJob(jobId) {
    return request.get(`/youtube/search/jobs/${jobId}`, { silentError: true })
  },

  getSearchPresetQuery(params = {}) {
    return request.get('/youtube/search/presets/query', { params })
  },

  list(params = {}) {
    return request.get('/youtube/videos', { params })
  },

  scanLocalRetention() {
    return request.post('/youtube/videos/local-retention/scan', {})
  },

  backfillHistoricalTitles() {
    return request.post('/youtube/title-translations/backfill', {})
  },

  importVideo(data) {
    return request.post('/youtube/videos/import', data, { timeout: 30000 })
  },

  createUrlImportJob(data) {
    return request.post('/youtube/videos/import/jobs', data)
  },

  getUrlImportJob(jobId) {
    return request.get(`/youtube/videos/import/jobs/${jobId}`, { silentError: true })
  },

  getVideoGroups() {
    return request.get('/youtube/video-groups')
  },

  createVideoGroup(data) {
    return request.post('/youtube/video-groups', data)
  },

  renameVideoGroup(groupId, data) {
    return request.patch(`/youtube/video-groups/${groupId}`, data)
  },

  deleteVideoGroup(groupId) {
    return request.delete(`/youtube/video-groups/${groupId}`)
  },

  moveVideosToGroup(data) {
    return request.patch('/youtube/videos/group', data)
  },

  updateStatus(videoId, data) {
    return request.patch(`/youtube/videos/${videoId}/status`, data)
  },

  resetProcessing(videoId, data = {}) {
    return request.post(`/youtube/videos/${videoId}/reset-processing`, data)
  },

  deleteVideo(videoId) {
    return request.delete(`/youtube/videos/${videoId}`)
  },

  deleteVideos(videoIds) {
    return request.post('/youtube/videos/batch-delete-items', { videoIds })
  },

  createWorkflowJob(data) {
    return request.post('/youtube/workflow/jobs', data)
  },

  createDownloadJob(data) {
    return request.post('/youtube/download/jobs', data)
  },

  createTranslateJob(data) {
    return request.post('/youtube/translate/jobs', data)
  },

  createAnalysisJob(data) {
    return request.post('/youtube/analysis/jobs', data)
  },

  createEditingIntroJob(data) {
    return request.post('/youtube/editing/intro/jobs', data)
  },

  getVideoAnalysis(videoId) {
    return request.get(`/youtube/videos/${videoId}/analysis`)
  },

  updateVideoAnalysis(videoId, data) {
    return request.patch(`/youtube/videos/${videoId}/analysis`, data)
  },

  updatePublishDraft(videoId, data) {
    return request.patch(`/youtube/videos/${videoId}/publish-draft`, data)
  },

  getPublishTagPresets() {
    return request.get('/publish/tag-presets')
  },

  updatePublishTagPresets(data) {
    return request.patch('/publish/tag-presets', data)
  },

  listWorkflowJobs(params = {}) {
    return request.get('/youtube/workflow/jobs', { params })
  },

  getWorkflowJob(jobId, config = {}) {
    return request.get(`/youtube/workflow/jobs/${jobId}`, config)
  },

  confirmWorkflowPublish(jobId, confirmed) {
    return request.post(`/youtube/workflow/jobs/${jobId}/publish-confirmation`, { confirmed })
  },

  confirmContentSafety(jobId, data) {
    return request.post(`/youtube/workflow/jobs/${jobId}/content-safety-confirmation`, data)
  },

  getSourcePreviewUrl(jobId) {
    return `${apiBaseUrl}/youtube/workflow/jobs/${encodeURIComponent(jobId)}/source-preview`
  },

  getWorkflowStatistics(params = {}) {
    return request.get('/youtube/workflow/statistics', { params })
  },

  getWorkflowTaskStatistics(jobId) {
    return request.get(`/youtube/workflow/statistics/tasks/${jobId}`)
  },

  getBilibiliCategories() {
    return request.get('/bilibili/categories')
  },

  getWorkflowSettings() {
    return request.get('/youtube/workflow/settings')
  },

  updateWorkflowSettings(data) {
    return request.put('/youtube/workflow/settings', data)
  }
}
