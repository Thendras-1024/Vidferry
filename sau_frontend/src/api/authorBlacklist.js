import request from '@/utils/request'

export const authorBlacklistApi = {
  list() { return request.get('/author-blacklist') },
  create(data) { return request.post('/author-blacklist', data) },
  update(id, data) { return request.patch(`/author-blacklist/${id}`, data) },
  remove(id) { return request.delete(`/author-blacklist/${id}`) }
}
