/** 跨模块会展引擎 API：执行历史、配额视图、进度推进等。 */
import { request } from './client'
import type {
  CircuitSoundTestTrace,
  ExhibitionHistory,
  QuotaSummary,
  DAGStatus,
  HandoverResult,
  SoundTestIssueResult,
  SoundTestReceipt,
} from '@/data/exhibition-types'

const EXHIBITION_BASE = '/api/exhibition'

export async function fetchBoothHistory(boothNo: string): Promise<ExhibitionHistory> {
  const response = await request(`${EXHIBITION_BASE}/${boothNo}/history`)
  if (!response.ok) throw new Error('执行历史查询失败')
  return await response.json()
}

export async function advanceConstructionNode(nodeId: number): Promise<{ ok: boolean; reason: string }> {
  const response = await request(`${EXHIBITION_BASE}/advance/${nodeId}`, { method: 'POST' })
  return await response.json()
}

export async function fetchQuotaSummary(): Promise<QuotaSummary> {
  const response = await request(`${EXHIBITION_BASE}/quota`)
  if (!response.ok) throw new Error('配额数据读取失败')
  return await response.json()
}

export async function signoffChecklist(checklistId: number): Promise<{ ok: boolean; reason: string }> {
  const response = await request(`${EXHIBITION_BASE}/checklist/${checklistId}/signoff`, { method: 'POST' })
  return await response.json()
}

export async function confirmHandover(handoverId: number): Promise<HandoverResult> {
  const response = await request(`${EXHIBITION_BASE}/handover/${handoverId}/confirm`, { method: 'POST' })
  return await response.json()
}

export async function issueChangeOrder(changeId: number): Promise<{ ok: boolean; reason: string }> {
  const response = await request(`${EXHIBITION_BASE}/change/${changeId}/issue`, { method: 'POST' })
  return await response.json()
}

export async function fetchSafetyStatus(boothNo: string): Promise<{ ok: boolean; reason: string }> {
  const response = await request(`${EXHIBITION_BASE}/safety/${boothNo}`)
  return await response.json()
}

export async function fetchDAGStatus(): Promise<DAGStatus> {
  const response = await request(`${EXHIBITION_BASE}/dag/validate`)
  return await response.json()
}

export async function fetchScheduleConflicts(): Promise<{ conflicts: Record<string, unknown>[]; count: number }> {
  const response = await request(`${EXHIBITION_BASE}/conflicts`)
  return await response.json()
}

/** 影音设备试音受理回执：核验结论、归属冲突、历史许可覆盖回路。 */
export async function fetchSoundTestReceipt(entryId: number): Promise<SoundTestReceipt> {
  const response = await request(`${EXHIBITION_BASE}/sound-test/device/${entryId}`)
  if (!response.ok) throw new Error('试音回执读取失败')
  return await response.json()
}

/** 申请办理试音许可（幂等：重投不多发）。 */
export async function applySoundTestPermit(entryId: number, remark?: string): Promise<SoundTestIssueResult> {
  const response = await request(`${EXHIBITION_BASE}/sound-test/device/${entryId}/issue`, {
    method: 'POST',
    body: JSON.stringify({ remark: remark ?? null }),
  })
  const payload = await response.json()
  if (!response.ok) {
    throw new Error(typeof payload?.detail === 'string' ? payload.detail : '试音许可办理被拒绝')
  }
  return payload
}

/** 用电配置工作台：回路支撑的试音许可追溯。 */
export async function fetchCircuitSoundTestTrace(circuitId: number): Promise<CircuitSoundTestTrace> {
  const response = await request(`${EXHIBITION_BASE}/sound-test/circuit/${circuitId}`)
  if (!response.ok) throw new Error('回路试音关联读取失败')
  return await response.json()
}