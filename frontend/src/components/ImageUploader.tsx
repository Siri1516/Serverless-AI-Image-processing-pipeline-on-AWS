import React, { useState, useRef, useCallback, useEffect } from 'react'
import { Upload, ImageIcon, X, CheckCircle, AlertCircle } from 'lucide-react'
import { uploadImage, pollUntilComplete } from '../lib/api'
import type { ImageRecord } from '../lib/types'

interface Props {
  onUploadStart: (record: ImageRecord) => void
  onUpdate: (record: ImageRecord) => void
}

type UploaderState = 'idle' | 'uploading' | 'processing' | 'done' | 'error'

const ACCEPTED_TYPES = ['image/jpeg', 'image/png', 'image/webp', 'image/gif']

export default function ImageUploader({ onUploadStart, onUpdate }: Props) {
  const [state, setState] = useState<UploaderState>('idle')
  const [dragOver, setDragOver] = useState(false)
  const [progress, setProgress] = useState(0)
  const [preview, setPreview] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [currentImageId, setCurrentImageId] = useState<string | null>(null)
  const fileInputRef = useRef<HTMLInputElement>(null)

  const handleFile = useCallback(
    async (file: File) => {
      if (!ACCEPTED_TYPES.includes(file.type)) {
        setError(`Unsupported file type: ${file.type}`)
        return
      }

      // Show local preview immediately
      const reader = new FileReader()
      reader.onload = (e) => setPreview(e.target?.result as string)
      reader.readAsDataURL(file)

      setError(null)
      setState('uploading')
      setProgress(0)

      try {
        const imageId = await uploadImage(file, (pct) => setProgress(pct))
        setCurrentImageId(imageId)
        setState('processing')

        // Stub record so the processing panel shows immediately
        const stubRecord: ImageRecord = {
          image_id: imageId,
          version: 'v1',
          original_filename: file.name,
          s3_raw_key: '',
          s3_processed_keys: {},
          status: 'uploaded',
          tagger_status: 'pending',
          moderator_status: 'pending',
          compressor_status: 'pending',
          metadata_status: 'pending',
          indexer_status: 'pending',
          tags: [],
          moderation_labels: [],
          color_palette: [],
          uploaded_at: new Date().toISOString(),
        }
        onUploadStart(stubRecord)

        await pollUntilComplete(imageId, (record) => {
          onUpdate(record)
        })

        setState('done')
      } catch (err) {
        setError(err instanceof Error ? err.message : 'Upload failed')
        setState('error')
      }
    },
    [onUploadStart, onUpdate]
  )

  const handleDrop = useCallback(
    (e: React.DragEvent) => {
      e.preventDefault()
      setDragOver(false)
      const file = e.dataTransfer.files[0]
      if (file) handleFile(file)
    },
    [handleFile]
  )

  const handleReset = () => {
    setState('idle')
    setPreview(null)
    setError(null)
    setProgress(0)
    setCurrentImageId(null)
    if (fileInputRef.current) fileInputRef.current.value = ''
  }

  return (
    <div className="card p-4">
      <h2 className="text-sm font-semibold text-gray-700 mb-3">Upload Image</h2>

      {state === 'idle' || state === 'error' ? (
        <div
          onDrop={handleDrop}
          onDragOver={(e) => { e.preventDefault(); setDragOver(true) }}
          onDragLeave={() => setDragOver(false)}
          onClick={() => fileInputRef.current?.click()}
          className={`border-2 border-dashed rounded-lg p-6 text-center cursor-pointer transition-colors ${
            dragOver
              ? 'border-indigo-400 bg-indigo-50'
              : 'border-gray-200 hover:border-indigo-300 hover:bg-gray-50'
          }`}
        >
          <Upload size={24} className="mx-auto text-gray-400 mb-2" />
          <p className="text-sm text-gray-600 font-medium">Drop image or click to upload</p>
          <p className="text-xs text-gray-400 mt-1">JPEG, PNG, WebP, GIF</p>
          <input
            ref={fileInputRef}
            type="file"
            accept={ACCEPTED_TYPES.join(',')}
            className="hidden"
            onChange={(e) => {
              const file = e.target.files?.[0]
              if (file) handleFile(file)
            }}
          />
        </div>
      ) : (
        <div className="space-y-3">
          {preview && (
            <div className="relative">
              <img
                src={preview}
                alt="Preview"
                className="w-full h-32 object-cover rounded-lg"
              />
              {state === 'done' && (
                <div className="absolute inset-0 flex items-center justify-center bg-black/20 rounded-lg">
                  <CheckCircle size={32} className="text-white drop-shadow" />
                </div>
              )}
            </div>
          )}

          {state === 'uploading' && (
            <div>
              <div className="flex justify-between text-xs text-gray-500 mb-1">
                <span>Uploading to S3…</span>
                <span>{progress}%</span>
              </div>
              <div className="h-2 bg-gray-100 rounded-full overflow-hidden">
                <div
                  className="h-full bg-indigo-500 rounded-full transition-all duration-300"
                  style={{ width: `${progress}%` }}
                />
              </div>
            </div>
          )}

          {state === 'processing' && (
            <div className="flex items-center gap-2 text-sm text-indigo-600">
              <div className="w-4 h-4 border-2 border-indigo-300 border-t-indigo-600 rounded-full animate-spin" />
              AI processing in progress…
            </div>
          )}

          {state === 'done' && (
            <div className="flex items-center gap-2 text-sm text-emerald-600">
              <CheckCircle size={16} />
              Processing complete!
            </div>
          )}

          {error && (
            <div className="flex items-center gap-2 text-sm text-red-600">
              <AlertCircle size={16} />
              {error}
            </div>
          )}

          {(state === 'done' || state === 'error') && (
            <button onClick={handleReset} className="btn-secondary w-full text-xs">
              Upload another
            </button>
          )}
        </div>
      )}
    </div>
  )
}
