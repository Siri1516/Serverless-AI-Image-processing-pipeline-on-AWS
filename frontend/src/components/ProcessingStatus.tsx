import React from 'react'
import { CheckCircle, XCircle, Loader, SkipForward } from 'lucide-react'
import ModerationBadge from './ModerationBadge'
import type { ImageRecord, ProcessorStatus } from '../lib/types'

interface Props {
  images: ImageRecord[]
}

const STAGES: { key: keyof ImageRecord; label: string; emoji: string }[] = [
  { key: 'tagger_status', label: 'Tag', emoji: '🏷️' },
  { key: 'moderator_status', label: 'Moderate', emoji: '🛡️' },
  { key: 'compressor_status', label: 'Compress', emoji: '🖼️' },
  { key: 'metadata_status', label: 'Extract', emoji: '📊' },
  { key: 'indexer_status', label: 'Index', emoji: '🔍' },
]

function StagePill({ status, label }: { status: ProcessorStatus; label: string }) {
  if (status === 'complete') {
    return (
      <span className="stage-pill-complete">
        <CheckCircle size={12} />
        {label}
      </span>
    )
  }
  if (status === 'failed') {
    return (
      <span className="stage-pill-failed">
        <XCircle size={12} />
        {label}
      </span>
    )
  }
  if (status === 'skipped') {
    return (
      <span className="stage-pill-pending">
        <SkipForward size={12} />
        {label}
      </span>
    )
  }
  // pending — check if pipeline is active
  return (
    <span className="stage-pill-pending">
      <span className="w-2 h-2 rounded-full bg-gray-300" />
      {label}
    </span>
  )
}

function ImageRow({ image }: { image: ImageRecord }) {
  const isActive = image.status === 'processing' || image.status === 'uploaded'
  const isDone = image.status === 'complete'
  const isFailed = image.status === 'failed'
  const isRejected = image.status === 'rejected'

  const completedStages = STAGES.filter(
    (s) => (image[s.key] as ProcessorStatus) === 'complete'
  ).length

  return (
    <div className="card p-4 space-y-3">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="text-sm font-medium text-gray-900 truncate">{image.original_filename}</p>
          <p className="text-xs text-gray-400 font-mono">{image.image_id.slice(0, 8)}…</p>
        </div>

        <div className="flex-shrink-0 flex items-center gap-2">
          {isActive && (
            <span className="badge bg-indigo-50 text-indigo-600 gap-1">
              <Loader size={10} className="animate-spin" />
              {completedStages}/5
            </span>
          )}
          {isDone && (
            <span className="badge bg-emerald-50 text-emerald-700">
              ✓ Complete
            </span>
          )}
          {isFailed && (
            <span className="badge bg-red-50 text-red-600">Failed</span>
          )}
          <ModerationBadge
            isSafe={image.is_safe}
            status={image.status}
            rejectionReason={image.rejection_reason}
          />
        </div>
      </div>

      {/* Stage pills */}
      <div className="flex flex-wrap gap-2">
        {STAGES.map((stage) => {
          const stageStatus = image[stage.key] as ProcessorStatus
          // Show as active if pipeline is running and this stage is still pending
          const effectiveStatus =
            isActive && stageStatus === 'pending' ? 'pending' : stageStatus
          return (
            <StagePill key={stage.key} status={effectiveStatus} label={stage.label} />
          )
        })}
      </div>

      {/* Rejection reason */}
      {isRejected && image.rejection_reason && (
        <div className="text-xs text-red-600 bg-red-50 rounded px-3 py-2">
          Rejected: {image.rejection_reason}
        </div>
      )}

      {/* Duration */}
      {image.processing_duration_ms != null && (
        <p className="text-xs text-gray-400">
          Processed in {image.processing_duration_ms.toLocaleString()}ms
        </p>
      )}
    </div>
  )
}

export default function ProcessingStatus({ images }: Props) {
  if (images.length === 0) {
    return (
      <div className="card p-12 text-center">
        <p className="text-gray-400 text-sm">No images in the processing queue.</p>
        <p className="text-gray-300 text-xs mt-1">Upload an image to see real-time processing status.</p>
      </div>
    )
  }

  return (
    <div className="space-y-3">
      {images.map((img) => (
        <ImageRow key={img.image_id} image={img} />
      ))}
    </div>
  )
}
