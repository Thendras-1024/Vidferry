import request from '@/utils/request'

export const subtitleAuditApi = {
  list(params = {}) {
    return request.get('/subtitle-audits', { params })
  },
  detail(jobId) {
    return request.get(`/subtitle-audits/${jobId}`)
  },
  sourceSubtitleFrame(jobId, frameIndex) {
    return `/subtitle-audits/${encodeURIComponent(jobId)}/source-subtitle-frames/${Number(frameIndex)}`
  },
  remove(jobIds) {
    return request.delete('/subtitle-audits', { data: { jobIds } })
  }
}
