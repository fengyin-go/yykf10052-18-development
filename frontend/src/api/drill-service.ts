/** 恢复演练接口封装：报告上传、更正、验收、补测和依据核对。 */
import { request } from './client'
import type { DrillAcceptance, DrillReport, DrillReply, DrillTodo } from '@/data/drill'

async function reply<T>(response: Response): Promise<DrillReply<T>> {
  if (!response.ok) throw new Error(`演练接口返回 ${response.status}`)
  return (await response.json()) as DrillReply<T>
}

export async function uploadReport(
  file: File,
  overrides: Record<string, string> = {},
): Promise<DrillReply<DrillReport>> {
  const form = new FormData()
  form.append('file', file)
  for (const [key, value] of Object.entries(overrides)) {
    if (value) form.append(key, value)
  }
  // multipart 请求不能带 JSON 的 Content-Type，让浏览器自己写 boundary。
  const response = await request('/api/drill/reports/import', {
    method: 'POST',
    headers: {},
    body: form,
  })
  return reply<DrillReport>(response)
}

export async function listReports(params: Record<string, string> = {}) {
  const query = new URLSearchParams(params)
  const response = await request(`/api/drill/reports?${query}`)
  const payload = (await response.json()) as { ok: boolean; items: DrillReport[] }
  return payload.items
}

export async function submitCorrection(payload: Record<string, unknown>): Promise<DrillReply<DrillReport>> {
  return reply<DrillReport>(await request('/api/drill/corrections', {
    method: 'POST',
    body: JSON.stringify(payload),
  }))
}

export async function submitAcceptance(payload: Record<string, unknown>): Promise<DrillReply<DrillAcceptance>> {
  return reply<DrillAcceptance>(await request('/api/drill/acceptances', {
    method: 'POST',
    body: JSON.stringify(payload),
  }))
}

export async function submitRetest(payload: Record<string, unknown>): Promise<DrillReply<DrillReport>> {
  return reply<DrillReport>(await request('/api/drill/retests', {
    method: 'POST',
    body: JSON.stringify(payload),
  }))
}

export async function finishAcceptance(payload: Record<string, unknown>): Promise<DrillReply<DrillAcceptance>> {
  return reply<DrillAcceptance>(await request('/api/drill/acceptances/finish', {
    method: 'POST',
    body: JSON.stringify(payload),
  }))
}

export async function loadTodos(drillId = ''): Promise<DrillTodo[]> {
  const query = drillId ? `?drill_id=${encodeURIComponent(drillId)}` : ''
  const response = await request(`/api/drill/todos${query}`)
  return ((await response.json()) as { items: DrillTodo[] }).items
}

export async function loadEvidence(params: Record<string, string>) {
  const query = new URLSearchParams(params)
  const response = await request(`/api/drill/evidence?${query}`)
  return (await response.json()) as DrillReply
}
