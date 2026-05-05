import React, { useState, useCallback, useEffect } from 'react'
import { Images, Activity } from 'lucide-react'
import ImageUploader from './components/ImageUploader'
import ProcessingStatus from './components/ProcessingStatus'
import ImageCatalog from './components/ImageCatalog'
import StatsGrid from './components/StatsGrid'
import TagCloud from './components/TagCloud'
import type { ImageRecord } from './lib/types'

type Tab = 'catalog' | 'processing'

export default function App() {
  const [activeTab, setActiveTab] = useState<Tab>('catalog')
  const [processingImages, setProcessingImages] = useState<ImageRecord[]>([])
  const [selectedTag, setSelectedTag] = useState<string | undefined>()
  const [catalogKey, setCatalogKey] = useState(0)

  const handleUploadStart = useCallback((record: ImageRecord) => {
    setProcessingImages((prev) => [record, ...prev])
    setActiveTab('processing')
  }, [])

  const handleProcessingUpdate = useCallback((record: ImageRecord) => {
    setProcessingImages((prev) =>
      prev.map((r) => (r.image_id === record.image_id ? record : r))
    )
    if (['complete', 'failed', 'rejected'].includes(record.status)) {
      // Refresh catalog when an image finishes
      setCatalogKey((k) => k + 1)
    }
  }, [])

  const handleTagSelect = useCallback((tag: string) => {
    setSelectedTag(tag)
    setActiveTab('catalog')
  }, [])

  return (
    <div className="min-h-screen bg-gray-50">
      {/* Header */}
      <header className="bg-white border-b border-gray-200 sticky top-0 z-10">
        <div className="max-w-screen-xl mx-auto px-6 py-4 flex items-center justify-between">
          <div className="flex items-center gap-3">
            <div className="w-8 h-8 bg-indigo-600 rounded-lg flex items-center justify-center">
              <Images size={18} className="text-white" />
            </div>
            <div>
              <h1 className="text-lg font-semibold text-gray-900">Image Pipeline</h1>
              <p className="text-xs text-gray-500">AWS Serverless AI Processing</p>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <span className="w-2 h-2 rounded-full bg-emerald-400 animate-pulse" />
            <span className="text-sm text-gray-500">Live</span>
          </div>
        </div>
      </header>

      <div className="max-w-screen-xl mx-auto px-6 py-6 flex gap-6">
        {/* Left sidebar */}
        <aside className="w-80 flex-shrink-0 flex flex-col gap-4">
          <ImageUploader
            onUploadStart={handleUploadStart}
            onUpdate={handleProcessingUpdate}
          />
          <StatsGrid />
          <TagCloud onTagSelect={handleTagSelect} selectedTag={selectedTag} />
        </aside>

        {/* Main content */}
        <main className="flex-1 min-w-0">
          {/* Tab switcher */}
          <div className="flex gap-1 p-1 bg-gray-100 rounded-lg w-fit mb-4">
            <button
              onClick={() => setActiveTab('catalog')}
              className={`flex items-center gap-2 px-4 py-2 rounded-md text-sm font-medium transition-colors ${
                activeTab === 'catalog'
                  ? 'bg-white text-gray-900 shadow-sm'
                  : 'text-gray-500 hover:text-gray-700'
              }`}
            >
              <Images size={16} />
              Catalog
            </button>
            <button
              onClick={() => setActiveTab('processing')}
              className={`flex items-center gap-2 px-4 py-2 rounded-md text-sm font-medium transition-colors ${
                activeTab === 'processing'
                  ? 'bg-white text-gray-900 shadow-sm'
                  : 'text-gray-500 hover:text-gray-700'
              }`}
            >
              <Activity size={16} />
              Processing
              {processingImages.filter(
                (r) => !['complete', 'failed', 'rejected'].includes(r.status)
              ).length > 0 && (
                <span className="w-2 h-2 rounded-full bg-indigo-500 animate-pulse" />
              )}
            </button>
          </div>

          {activeTab === 'catalog' ? (
            <ImageCatalog
              key={catalogKey}
              tagFilter={selectedTag}
              onTagFilterChange={setSelectedTag}
            />
          ) : (
            <ProcessingStatus images={processingImages} />
          )}
        </main>
      </div>
    </div>
  )
}
