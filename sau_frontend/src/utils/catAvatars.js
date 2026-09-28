import { userWorkspaceStorageKey } from './userWorkspaceStorage'

export const CAT_AVATARS = Array.from({ length: 9 }, (_, index) => ({
  id: String(index + 1),
  name: `猫咪 ${index + 1}`,
  src: `/cat-avatars/${index + 1}.jpg`,
}))

export const DEFAULT_USER_AVATAR = '/cat-avatars/6.jpg'
export const DEFAULT_AGENT_AVATAR = '/cat-avatars/4.jpg'
export const AGENT_AVATAR_STORAGE_NAME = 'agent.avatar'

export const getAgentAvatar = userId => {
  const key = userWorkspaceStorageKey(userId, AGENT_AVATAR_STORAGE_NAME)
  if (!key) return DEFAULT_AGENT_AVATAR
  try {
    const saved = localStorage.getItem(key)
    return CAT_AVATARS.some(item => item.src === saved) ? saved : DEFAULT_AGENT_AVATAR
  } catch {
    return DEFAULT_AGENT_AVATAR
  }
}

export const saveAgentAvatar = (userId, src) => {
  const key = userWorkspaceStorageKey(userId, AGENT_AVATAR_STORAGE_NAME)
  if (!key || !CAT_AVATARS.some(item => item.src === src)) throw new Error('头像选项无效')
  localStorage.setItem(key, src)
  return src
}
