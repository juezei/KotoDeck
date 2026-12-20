import { beforeEach } from 'vitest'

function makeSafeResponse(urlStr: string): Response {
  let path = ''
  try {
    path = new URL(urlStr, 'http://127.0.0.1:8765').pathname
  } catch {
    path = urlStr
  }
  if (path === '/api/auth/handshake') {
    return new Response(
      JSON.stringify({ ok: true, service: 'KotoDeck Test Mock', version: 'test', token: 'mock-token' }),
      { status: 200, headers: { 'Content-Type': 'application/json' } }
    )
  }
  // 默认返回 503 模拟后端未 mock / 不可达，让组件走自身的 catch 降级，绝不直连 127.0.0.1:8765
  return new Response(
    JSON.stringify({ error: `Unmocked fetch blocked in Vitest: ${path}` }),
    { status: 503, headers: { 'Content-Type': 'application/json' } }
  )
}

// 统一拦截单测中未显式 mock 的 fetch，彻底阻止直连本机 127.0.0.1:8765 生产实例
beforeEach(() => {
  globalThis.fetch = (async (input: RequestInfo | URL) => {
    const urlStr = typeof input === 'string'
      ? input
      : input instanceof URL
        ? input.href
        : input.url
    return makeSafeResponse(urlStr)
  }) as typeof fetch
})
