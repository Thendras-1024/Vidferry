import request from '@/utils/request'

export const viralAnalysisApi = {
  batches(params) { return request.get('/viral-analysis/batches', { params }) },
  batch(batchId) { return request.get(`/viral-analysis/batches/${encodeURIComponent(batchId)}`) },
  search(payload) { return request.post('/viral-analysis/search', payload) },
  analyze(itemIds, analysisMode = 'deep') { return request.post('/viral-analysis/analyze', { itemIds, analysisMode }) },
  action(action, itemIds) { return request.post('/viral-analysis/actions', { action, itemIds }) },
  confirmProposal(proposalId) { return request.post(`/viral-analysis/actions/${encodeURIComponent(proposalId)}/confirm`) },
  state(itemIds, state) { return request.post('/viral-analysis/items/state', { itemIds, state }) }
}
