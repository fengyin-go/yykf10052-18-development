/** 恢复演练：报告依据、设备验收、设备待办与依据核对。 */

export type DrillVersion = {
  version: number
  conclusion: string
  duration_seconds: number | null
  source: string
  operator?: string
  note?: string
  at: string
  fingerprint: string
}

export type DrillMaterial = {
  current_version: number
  status: string
  versions: DrillVersion[]
}

export type DrillReport = {
  id: number
  演练编号: string
  设备编号: string
  报告名称: string
  接收文件名: string
  content_digest: string
  fingerprint: string
  imported_at: string
  status: string
  项目结论: Record<string, [string, number]>
  materials: Record<string, DrillMaterial>
  source_history: { file_name: string; content_digest: string; at: string }[]
  todo?: DrillTodo
}

export type DrillTodo = {
  id: number
  演练编号: string
  设备编号: string
  status: string
  pending: boolean
  abnormal: boolean
  验收清单: DrillItem[]
  可签收项目: string[]
  复测项目: string[]
  问题项目: string[]
  附注: string
}

export type DrillItem = {
  project: string
  设备编号: string
  演练编号: string
  report_id: number
  accepted_version: number
  conclusion: string
  duration_seconds: number | null
  gate_status: string
  approved: boolean
  retest: boolean
  signed_version?: number
  signed_conclusion?: string
  signed_duration_seconds?: number | null
}

export type DrillAcceptance = {
  id: number
  演练编号: string
  设备编号: string
  status: string
  pending: boolean
  items: DrillItem[]
  可签收项目: string[]
  复测项目: string[]
  问题项目: string[]
  has_open_retest: boolean
  accepted_at: string
}

export type DrillEvidence = {
  project: string
  设备编号: string
  演练编号: string
  report_id: number
  accepted_version: number
  conclusion: string
  duration_seconds: number | null
  gate_status: string
  frozen_fingerprint: string
  signed: {
    version: number | null
    conclusion: string | null
    duration_seconds: number | null
    fingerprint: string | null
    source: string | null
  }
  history: DrillVersion[]
  report_history: DrillVersion[]
}

export type DrillReply<T = unknown> = {
  ok: boolean
  message: string
  duplicate?: boolean
  report?: T
  acceptance?: DrillAcceptance
  todo?: DrillTodo
}
