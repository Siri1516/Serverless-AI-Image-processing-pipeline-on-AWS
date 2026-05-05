export type ProcessingStatus =
  | 'uploaded'
  | 'processing'
  | 'complete'
  | 'failed'
  | 'rejected'

export type ProcessorStatus = 'pending' | 'complete' | 'failed' | 'skipped'

export interface TagResult {
  label: string
  confidence: number
  parents: string[]
}

export interface ModerationLabel {
  label: string
  confidence: number
  parent_name?: string
}

export interface Dimensions {
  width: number
  height: number
  format: string
  size_bytes: number
  mode: string
}

export interface ExifData {
  camera_make?: string
  camera_model?: string
  lens?: string
  iso?: number
  shutter_speed?: string
  aperture?: string
  focal_length?: string
  gps_lat?: number
  gps_lon?: number
  taken_at?: string
}

export interface ImageRecord {
  image_id: string
  version: string
  original_filename: string
  s3_raw_key: string
  s3_processed_keys: Record<string, string>
  image_urls?: Record<string, string>
  api_key_id?: string
  status: ProcessingStatus

  // Per-processor statuses
  tagger_status: ProcessorStatus
  moderator_status: ProcessorStatus
  compressor_status: ProcessorStatus
  metadata_status: ProcessorStatus
  indexer_status: ProcessorStatus

  // AI results
  tags: TagResult[]
  primary_tag?: string
  confidence_score?: number
  moderation_labels: ModerationLabel[]
  is_safe?: boolean
  rejection_reason?: string

  // Image metadata
  dimensions?: Dimensions
  exif_data?: ExifData
  color_palette: string[]

  // Timing
  uploaded_at: string
  processed_at?: string
  processing_duration_ms?: number
}

export interface ListResponse {
  items: ImageRecord[]
  count: number
  next_cursor?: string
}

export interface UploadResponse {
  image_id: string
  upload_url: string
  expires_in: number
}

export interface ListFilters {
  status?: ProcessingStatus
  tag?: string
  min_confidence?: number
  safe_only?: boolean
  limit?: number
  cursor?: string
}

export interface PipelineStats {
  total: number
  avgDurationMs: number
  topTag: string
  rejectionRate: number
}
