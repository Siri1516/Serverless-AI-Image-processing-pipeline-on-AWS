import type {
  ImageRecord,
  ListResponse,
  UploadResponse,
  ListFilters,
} from './types'

const BASE_URL = import.meta.env.VITE_API_BASE_URL as string
const API_KEY = import.meta.env.VITE_API_KEY as string

if (!BASE_URL) {
  console.warn('VITE_API_BASE_URL is not set — API calls will fail')
}

function headers(): Record<string, string> {
  return {
    'Content-Type': 'application/json',
    'X-API-Key': API_KEY || '',
  }
}

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const res = await fetch(`${BASE_URL}${path}`, {
    ...options,
    headers: { ...headers(), ...(options.headers as Record<string, string>) },
  })

  if (!res.ok) {
    const body = await res.json().catch(() => ({ error: res.statusText }))
    throw new Error(body.error || `HTTP ${res.status}`)
  }

  return res.json()
}

export async function initiateUpload(
  file: File
): Promise<UploadResponse> {
  return request<UploadResponse>('/images', {
    method: 'POST',
    body: JSON.stringify({
      filename: file.name,
      content_type: file.type,
    }),
  })
}

export async function uploadToS3(
  uploadUrl: string,
  file: File,
  onProgress?: (pct: number) => void
): Promise<void> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest()

    xhr.upload.addEventListener('progress', (e) => {
      if (e.lengthComputable && onProgress) {
        onProgress(Math.round((e.loaded / e.total) * 100))
      }
    })

    xhr.addEventListener('load', () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        resolve()
      } else {
        reject(new Error(`S3 upload failed: HTTP ${xhr.status}`))
      }
    })

    xhr.addEventListener('error', () => reject(new Error('Network error during S3 upload')))
    xhr.addEventListener('abort', () => reject(new Error('Upload aborted')))

    xhr.open('PUT', uploadUrl)
    xhr.setRequestHeader('Content-Type', file.type)
    xhr.send(file)
  })
}

export async function getImage(imageId: string): Promise<ImageRecord> {
  return request<ImageRecord>(`/images/${imageId}`)
}

export async function listImages(filters: ListFilters = {}): Promise<ListResponse> {
  const params = new URLSearchParams()
  if (filters.status) params.set('status', filters.status)
  if (filters.tag) params.set('tag', filters.tag)
  if (filters.min_confidence != null) params.set('min_confidence', String(filters.min_confidence))
  if (filters.safe_only != null) params.set('safe_only', filters.safe_only ? 'true' : 'false')
  if (filters.limit) params.set('limit', String(filters.limit))
  if (filters.cursor) params.set('cursor', filters.cursor)

  const qs = params.toString()
  return request<ListResponse>(`/images${qs ? '?' + qs : ''}`)
}

export async function uploadImage(
  file: File,
  onProgress?: (pct: number) => void
): Promise<string> {
  const { image_id, upload_url } = await initiateUpload(file)
  await uploadToS3(upload_url, file, onProgress)
  return image_id
}

export async function pollUntilComplete(
  imageId: string,
  onUpdate: (record: ImageRecord) => void,
  intervalMs = 2000,
  maxAttempts = 90
): Promise<ImageRecord> {
  for (let i = 0; i < maxAttempts; i++) {
    const record = await getImage(imageId)
    onUpdate(record)

    if (['complete', 'failed', 'rejected'].includes(record.status)) {
      return record
    }

    await new Promise((r) => setTimeout(r, intervalMs))
  }

  throw new Error(`Image ${imageId} did not complete processing within timeout`)
}
