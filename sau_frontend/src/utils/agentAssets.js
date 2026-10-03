const configuredApiBaseUrl = import.meta.env?.VITE_API_BASE_URL

export const agentApiBaseUrl = configuredApiBaseUrl && configuredApiBaseUrl !== '/'
  ? configuredApiBaseUrl.replace(/\/$/, '')
  : (import.meta.env?.DEV ? '/api' : '')

export const resolveAgentAssetUrl = (value, baseUrl = agentApiBaseUrl) => {
  const url = String(value || '').trim()
  const base = String(baseUrl || '').replace(/\/$/, '')
  return url.startsWith('/agents/') && base ? `${base}${url}` : url
}
