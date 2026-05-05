import React from 'react'
import { ShieldCheck, ShieldX, Shield } from 'lucide-react'
import type { ProcessingStatus } from '../lib/types'

interface Props {
  isSafe?: boolean
  status: ProcessingStatus
  rejectionReason?: string
  size?: 'sm' | 'md'
}

export default function ModerationBadge({ isSafe, status, rejectionReason, size = 'sm' }: Props) {
  const iconSize = size === 'sm' ? 12 : 14

  if (status === 'rejected') {
    return (
      <span
        className="badge bg-red-100 text-red-700 gap-1"
        title={rejectionReason ? `Rejected: ${rejectionReason}` : 'Rejected by moderation'}
      >
        <ShieldX size={iconSize} />
        {size === 'md' ? `Rejected${rejectionReason ? `: ${rejectionReason}` : ''}` : 'Rejected'}
      </span>
    )
  }

  if (isSafe === true) {
    return (
      <span className="badge bg-emerald-50 text-emerald-700 gap-1">
        <ShieldCheck size={iconSize} />
        Safe
      </span>
    )
  }

  if (isSafe === false) {
    return (
      <span className="badge bg-red-100 text-red-700 gap-1">
        <ShieldX size={iconSize} />
        Unsafe
      </span>
    )
  }

  return (
    <span className="badge bg-gray-100 text-gray-400 gap-1">
      <Shield size={iconSize} />
      Checking
    </span>
  )
}
