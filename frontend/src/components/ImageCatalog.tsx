import React, { useState, useEffect, useRef, useCallback } from 'react'
import { X, Download, Clock, Tag, ChevronDown } from 'lucide-react'
import { listImages } from '../lib/api'
import ModerationBadge from './ModerationBadge'
import type { ImageRecord } from '../lib/types'

interface Props {
  tagFilter?: string
  onTagFilterChange: (tag: string | undefined) => void
}

interface DetailPanelProps {
  image: ImageRecord
  onClose: () => void
}

function DetailPanel({ image, onClose }: DetailPanelProps) {
  return (
    <div className="fixed inset-0 z-50 flex">
      <div className="flex-1 bg-black/40" onClick={onClose} />
      <div className="w-96 bg-white shadow-2xl overflow-y-auto flex flex-col">
        <div className="flex items-center justify-between p-4 border-b">
          <h3 className="font-semibold text-gray-900 truncate pr-2">{image.original_filename}</h3>
          <button onClick={onClose} className="text-gray-400 hover:text-gray-600 flex-shrink-0">
            <X size={20} />
          </button>
        </div>

        <div className="flex-1 p-4 space-y-5">
          {/* Image previews */}
          {image.image_urls && (
            <div>
              <p className="text-xs font-semibold text-gray-500 uppercase tracking-wide mb-2">Variants</p>
              <div className="space-y-2">
                {Object.entries(image.image_urls).map(([size, url]) => (
                  <div key={size} className="flex items-center justify-between p-2 bg-gray-50 rounded-lg">
                    <span className="text-sm text-gray-700 capitalize">{size}</span>
                    <a
                      href={url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="flex items-center gap-1 text-xs text-indigo-600 hover:text-indigo-800"
                    >
                      <Download size={12} />
                      Download
                    </a>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Tags */}
          {image.tags?.length > 0 && (
            <div>
              <p className="text-xs font-semibold text-gray-500 uppercase tracking-wide mb-2">AI Tags</p>
              <div className="space-y-1.5">
                {image.tags.map((tag) => (
                  <div key={tag.label} className="flex items-center gap-2">
                    <span className="text-sm text-gray-700 flex-1">{tag.label}</span>
                    <div className="w-24 h-1.5 bg-gray-100 rounded-full overflow-hidden">
                      <div
                        className="h-full bg-indigo-500 rounded-full"
                        style={{ width: `${tag.confidence}%` }}
                      />
                    </div>
                    <span className="text-xs text-gray-400 w-10 text-right">
                      {tag.confidence.toFixed(0)}%
                    </span>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Color palette */}
          {image.color_palette?.length > 0 && (
            <div>
              <p className="text-xs font-semibold text-gray-500 uppercase tracking-wide mb-2">Color Palette</p>
              <div className="flex gap-2">
                {image.color_palette.map((hex) => (
                  <div key={hex} className="flex flex-col items-center gap-1">
                    <div
                      className="w-9 h-9 rounded-lg shadow-sm border border-gray-200"
                      style={{ backgroundColor: hex }}
                      title={hex}
                    />
                    <span className="text-xs text-gray-400 font-mono">{hex}</span>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Dimensions */}
          {image.dimensions && (
            <div>
              <p className="text-xs font-semibold text-gray-500 uppercase tracking-wide mb-2">Image Info</p>
              <table className="w-full text-sm">
                <tbody className="divide-y divide-gray-50">
                  {[
                    ['Dimensions', `${image.dimensions.width} × ${image.dimensions.height}px`],
                    ['Format', image.dimensions.format],
                    ['File size', `${(image.dimensions.size_bytes / 1024).toFixed(1)} KB`],
                    ['Color mode', image.dimensions.mode],
                  ].map(([k, v]) => (
                    <tr key={k}>
                      <td className="py-1 text-gray-500 pr-4">{k}</td>
                      <td className="py-1 text-gray-900 font-medium">{v}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {/* EXIF data */}
          {image.exif_data && Object.keys(image.exif_data).length > 0 && (
            <div>
              <p className="text-xs font-semibold text-gray-500 uppercase tracking-wide mb-2">EXIF Data</p>
              <table className="w-full text-sm">
                <tbody className="divide-y divide-gray-50">
                  {Object.entries(image.exif_data)
                    .filter(([, v]) => v != null)
                    .map(([k, v]) => (
                      <tr key={k}>
                        <td className="py-1 text-gray-500 pr-4 capitalize">
                          {k.replace(/_/g, ' ')}
                        </td>
                        <td className="py-1 text-gray-900 font-medium">{String(v)}</td>
                      </tr>
                    ))}
                </tbody>
              </table>
            </div>
          )}

          {/* Processing info */}
          <div>
            <p className="text-xs font-semibold text-gray-500 uppercase tracking-wide mb-2">Processing</p>
            <table className="w-full text-sm">
              <tbody className="divide-y divide-gray-50">
                <tr>
                  <td className="py-1 text-gray-500 pr-4">Uploaded</td>
                  <td className="py-1 text-gray-900">{new Date(image.uploaded_at).toLocaleString()}</td>
                </tr>
                {image.processing_duration_ms && (
                  <tr>
                    <td className="py-1 text-gray-500 pr-4">Duration</td>
                    <td className="py-1 text-gray-900">{image.processing_duration_ms.toLocaleString()}ms</td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </div>
  )
}

function ImageCard({ image, onClick }: { image: ImageRecord; onClick: () => void }) {
  const thumbnail = image.image_urls?.thumbnail || image.image_urls?.medium

  return (
    <div
      className="card overflow-hidden cursor-pointer hover:shadow-md transition-shadow group"
      onClick={onClick}
    >
      {thumbnail ? (
        <img
          src={thumbnail}
          alt={image.original_filename}
          className="w-full h-36 object-cover group-hover:scale-105 transition-transform duration-300"
          loading="lazy"
        />
      ) : (
        <div className="w-full h-36 bg-gray-100 flex items-center justify-center">
          <span className="text-gray-300 text-4xl">🖼️</span>
        </div>
      )}

      <div className="p-3 space-y-2">
        <p className="text-sm font-medium text-gray-900 truncate">{image.original_filename}</p>

        <div className="flex items-center justify-between gap-2">
          {image.primary_tag && (
            <span className="badge bg-indigo-50 text-indigo-700 flex items-center gap-1">
              <Tag size={10} />
              {image.primary_tag}
            </span>
          )}
          <ModerationBadge isSafe={image.is_safe} status={image.status} />
        </div>

        {image.processing_duration_ms && (
          <p className="text-xs text-gray-400 flex items-center gap-1">
            <Clock size={10} />
            {(image.processing_duration_ms / 1000).toFixed(1)}s
          </p>
        )}
      </div>
    </div>
  )
}

export default function ImageCatalog({ tagFilter, onTagFilterChange }: Props) {
  const [images, setImages] = useState<ImageRecord[]>([])
  const [loading, setLoading] = useState(true)
  const [loadingMore, setLoadingMore] = useState(false)
  const [nextCursor, setNextCursor] = useState<string | undefined>()
  const [selectedImage, setSelectedImage] = useState<ImageRecord | null>(null)
  const loaderRef = useRef<HTMLDivElement>(null)

  const fetchImages = useCallback(
    async (cursor?: string, tag?: string) => {
      const isFirst = !cursor
      if (isFirst) setLoading(true)
      else setLoadingMore(true)

      try {
        const res = await listImages({
          status: tag ? undefined : 'complete',
          tag: tag || undefined,
          limit: 20,
          cursor,
          safe_only: true,
        })

        setImages((prev) => (isFirst ? res.items : [...prev, ...res.items]))
        setNextCursor(res.next_cursor)
      } catch (err) {
        console.error('Failed to fetch images:', err)
      } finally {
        setLoading(false)
        setLoadingMore(false)
      }
    },
    []
  )

  // Refetch when tag filter changes
  useEffect(() => {
    setNextCursor(undefined)
    fetchImages(undefined, tagFilter)
  }, [tagFilter, fetchImages])

  // Infinite scroll via IntersectionObserver
  useEffect(() => {
    if (!loaderRef.current) return

    const observer = new IntersectionObserver(
      (entries) => {
        if (entries[0].isIntersecting && nextCursor && !loadingMore) {
          fetchImages(nextCursor, tagFilter)
        }
      },
      { threshold: 0.1 }
    )

    observer.observe(loaderRef.current)
    return () => observer.disconnect()
  }, [nextCursor, loadingMore, fetchImages, tagFilter])

  return (
    <div>
      {/* Filter bar */}
      <div className="flex items-center gap-3 mb-4">
        {tagFilter && (
          <div className="flex items-center gap-2 px-3 py-1.5 bg-indigo-50 text-indigo-700 rounded-full text-sm">
            <Tag size={12} />
            {tagFilter}
            <button
              onClick={() => onTagFilterChange(undefined)}
              className="ml-1 hover:text-indigo-900"
            >
              <X size={12} />
            </button>
          </div>
        )}
        <p className="text-sm text-gray-500">
          {images.length} image{images.length !== 1 ? 's' : ''}
          {tagFilter ? ` tagged "${tagFilter}"` : ' processed'}
        </p>
      </div>

      {loading ? (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
          {[...Array(6)].map((_, i) => (
            <div key={i} className="card h-52 animate-pulse bg-gray-50" />
          ))}
        </div>
      ) : images.length === 0 ? (
        <div className="card p-16 text-center">
          <p className="text-gray-400">No images found{tagFilter ? ` for tag "${tagFilter}"` : ''}.</p>
          <p className="text-gray-300 text-sm mt-1">Upload some images to populate the catalog.</p>
        </div>
      ) : (
        <>
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
            {images.map((img) => (
              <ImageCard key={img.image_id} image={img} onClick={() => setSelectedImage(img)} />
            ))}
          </div>

          {/* Infinite scroll sentinel */}
          <div ref={loaderRef} className="h-8 mt-4 flex items-center justify-center">
            {loadingMore && (
              <div className="flex items-center gap-2 text-sm text-gray-400">
                <div className="w-4 h-4 border-2 border-gray-200 border-t-gray-400 rounded-full animate-spin" />
                Loading more…
              </div>
            )}
          </div>
        </>
      )}

      {selectedImage && (
        <DetailPanel image={selectedImage} onClose={() => setSelectedImage(null)} />
      )}
    </div>
  )
}
