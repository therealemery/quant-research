export async function request(kind, payload) {
  const get = payload === undefined
  const path = kind === 'state' ? '/api/state' : `/api/${kind}`
  let response
  try {
    response = await fetch(path, get
      ? { method: 'GET', headers: { Accept: 'application/json' } }
      : {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
          body: JSON.stringify(payload),
        })
  } catch {
    throw new Error('无法连接本地工作台，请确认服务仍在运行。')
  }
  let data = null
  try {
    data = await response.json()
  } catch {
    data = null
  }
  if (!response.ok) {
    throw new Error(data?.error || '操作未完成，请稍后重试。')
  }
  if (data === null) {
    throw new Error('工作台返回了无法解析的内容。')
  }
  return data
}
