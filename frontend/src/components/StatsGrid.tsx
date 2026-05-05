import React, { useState, useEffect } from 'react'
import { Images, Clock, Tag, Shield } from 'lucide-react'
import { listImages } from '../lib/api'
import type { PipelineStats } from '../lib/types'

const REFRESH_INTERVAL = 30_000

function MetricCard({
  icon: Icon,
  label,
  value,
  color,
}: {
  icon: React.ElementType
  label: string
  value: string
  color: string
}) {
  return (
    <div className="card p-3 flex items-center gap-3">
      <div className={`w-9 h-9 rounded-lg flex items-center justify-center flex-shrink-0 ${color}`}>
        <Icon size={16} />
      </div>
      <div className="min-w-0">
        <p className="text-xs text-gray-500 truncate">{label}</p>
        <p className="text-base font-semibold text-gray-900 truncate">{value}</p>
      </div>
    </div>
  )
}

export default function StatsGrid() {
  const [stats, setStats] = useState<PipelineStats | null>(null)
  const [loading, setLoading] = useState(true)

  async function fetchStats() {
    try {
      const res = await listImages({ status: 'complete', limit: 100 })
      const items = res.items

      if (items.length === 0) {
        setStats({ total: 0, avgDurationMs: 0, topTag: '—', rejectionRate: 0 })
        return
      }

      const totalWithDuration = items.filter((i) => i.processing_duration_ms != null)
      const avgMs =
        totalWithDuration.length > 0
          ? Math.round(
              totalWithDuration.reduce((sum, i) => sum + (i.processing_duration_ms || 0), 0) /
                totalWithDuration.length
            )
          : 0

      // Tag frequency count
      const tagCounts: Record<string, number> = {}
      items.forEach((img) => {
        if (img.primary_tag) {
          tagCounts[img.primary_tag] = (tagCounts[img.primary_tag] || 0) + 1
        }
      })
      const topTag =
        Object.entries(tagCounts).sort((a, b) => b[1] - a[1])[0]?.[0] || '—'

      // Fetch rejected images for rejection rate
      let rejectedCount = 0
      try {
        const rejected = await listImages({ status: 'rejected', limit: 100, safe_only: false })
        rejectedCount = rejected.count
      } catch {
        // Non-critical
      }

      const total = items.length
      const rejectionRate =
        total + rejectedCount > 0
          ? Math.round((rejectedCount / (total + rejectedCount)) * 100)
          : 0

      setStats({ total, avgDurationMs: avgMs, topTag, rejectionRate })
    } catch (err) {
      console.error('Failed to fetch stats:', err)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    fetchStats()
    const interval = setInterval(fetchStats, REFRESH_INTERVAL)
    return () => clearInterval(interval)
  }, [])

  if (loading) {
    return (
      <div className="grid grid-cols-2 gap-2">
        {[...Array(4)].map((_, i) => (
          <div key={i} className="card p-3 h-16 animate-pulse bg-gray-50" />
        ))}
      </div>
    )
  }

  return (
    <div className="grid grid-cols-2 gap-2">
      <MetricCard
        icon={Images}
        label="Processed"
        value={stats?.total.toLocaleString() ?? '0'}
        color="bg-indigo-50 text-indigo-600"
      />
      <MetricCard
        icon={Clock}
        label="Avg Duration"
        value={stats?.avgDurationMs ? `${(stats.avgDurationMs / 1000).toFixed(1)}s` : '—'}
        color="bg-amber-50 text-amber-600"
      />
      <MetricCard
        icon={Tag}
        label="Top Tag"
        value={stats?.topTag ?? '—'}
        color="bg-emerald-50 text-emerald-600"
      />
      <MetricCard
        icon={Shield}
        label="Rejection Rate"
        value={stats != null ? `${stats.rejectionRate}%` : '—'}
        color={
          (stats?.rejectionRate ?? 0) > 10
            ? 'bg-red-50 text-red-600'
            : 'bg-gray-50 text-gray-500'
        }
      />
    </div>
  )
}
