import React, { useState, useEffect } from 'react'
import { listImages } from '../lib/api'

interface TagStat {
  label: string
  count: number
  avgConfidence: number
}

interface Props {
  onTagSelect: (tag: string) => void
  selectedTag?: string
}

export default function TagCloud({ onTagSelect, selectedTag }: Props) {
  const [tags, setTags] = useState<TagStat[]>([])
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    async function fetchTags() {
      try {
        const res = await listImages({ status: 'complete', limit: 100 })
        const tagMap: Record<string, { count: number; totalConf: number }> = {}

        res.items.forEach((img) => {
          img.tags?.forEach((t) => {
            const key = t.label.toLowerCase()
            if (!tagMap[key]) tagMap[key] = { count: 0, totalConf: 0 }
            tagMap[key].count++
            tagMap[key].totalConf += t.confidence
          })
        })

        const sorted = Object.entries(tagMap)
          .map(([label, { count, totalConf }]) => ({
            label,
            count,
            avgConfidence: totalConf / count,
          }))
          .sort((a, b) => b.count - a.count)
          .slice(0, 30)

        setTags(sorted)
      } catch (err) {
        console.error('Failed to load tag cloud:', err)
      } finally {
        setLoading(false)
      }
    }

    fetchTags()
  }, [])

  if (loading) {
    return (
      <div className="card p-4">
        <h2 className="text-sm font-semibold text-gray-700 mb-3">Tag Cloud</h2>
        <div className="h-32 animate-pulse bg-gray-50 rounded" />
      </div>
    )
  }

  if (tags.length === 0) {
    return (
      <div className="card p-4">
        <h2 className="text-sm font-semibold text-gray-700 mb-2">Tag Cloud</h2>
        <p className="text-xs text-gray-400">No tags yet — upload some images!</p>
      </div>
    )
  }

  const maxCount = tags[0]?.count || 1

  // SVG tag cloud layout
  const width = 272
  const lineHeight = 28
  const padding = 8
  const rows: TagStat[][] = []
  let currentRow: TagStat[] = []
  let rowWidth = 0

  tags.forEach((tag) => {
    const fontSize = 10 + Math.round((tag.count / maxCount) * 10)
    const tagWidth = tag.label.length * fontSize * 0.6 + 16
    if (rowWidth + tagWidth > width - padding * 2 && currentRow.length > 0) {
      rows.push(currentRow)
      currentRow = [tag]
      rowWidth = tagWidth
    } else {
      currentRow.push(tag)
      rowWidth += tagWidth + 8
    }
  })
  if (currentRow.length > 0) rows.push(currentRow)

  const svgHeight = rows.length * lineHeight + padding * 2

  // Confidence → color interpolation: green (high) to indigo (medium) to gray (low)
  function tagColor(confidence: number, isSelected: boolean): string {
    if (isSelected) return '#6366f1'
    if (confidence >= 90) return '#10b981'
    if (confidence >= 80) return '#6366f1'
    return '#94a3b8'
  }

  return (
    <div className="card p-4">
      <div className="flex items-center justify-between mb-3">
        <h2 className="text-sm font-semibold text-gray-700">Tag Cloud</h2>
        {selectedTag && (
          <button
            onClick={() => onTagSelect('')}
            className="text-xs text-gray-400 hover:text-gray-600"
          >
            Clear filter
          </button>
        )}
      </div>

      <svg width={width} height={svgHeight} className="overflow-visible">
        {rows.map((row, ri) => {
          let x = padding
          return row.map((tag) => {
            const fontSize = 10 + Math.round((tag.count / maxCount) * 10)
            const tagWidth = tag.label.length * fontSize * 0.6 + 16
            const y = padding + ri * lineHeight + lineHeight / 2
            const cx = x + tagWidth / 2
            x += tagWidth + 8

            const isSelected = tag.label === selectedTag

            return (
              <g
                key={tag.label}
                onClick={() => onTagSelect(tag.label)}
                className="cursor-pointer"
                style={{ userSelect: 'none' }}
              >
                <text
                  x={cx}
                  y={y}
                  textAnchor="middle"
                  dominantBaseline="middle"
                  fontSize={fontSize}
                  fontWeight={isSelected ? 700 : 500}
                  fill={tagColor(tag.avgConfidence, isSelected)}
                  style={{ transition: 'fill 0.2s' }}
                >
                  {tag.label}
                </text>
                {isSelected && (
                  <rect
                    x={cx - tagWidth / 2}
                    y={y - lineHeight / 2 + 2}
                    width={tagWidth}
                    height={lineHeight - 4}
                    rx={4}
                    fill="#6366f1"
                    fillOpacity={0.08}
                  />
                )}
              </g>
            )
          })
        })}
      </svg>
    </div>
  )
}
