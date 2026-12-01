import React from 'react'
import { version } from '../../package.json'
import './HomePage.css'

interface ReleaseEntry {
  version: string
  summary: string
}

interface HomeStats {
  totalModels: number
  totalApps: number
  queriesThisWeek: number
  savedQueriesCount: number
}

interface RoadmapItem {
  label: string
  status: 'In progress' | 'Planned'
}

export const CURRENT_VERSION = `v${version}`
const CURRENT_RELEASE_NOTES = [
  'Computed fields add application-defined values to query results and CSV or JSON exports.',
  'Select computed fields in the Query Builder and sort them locally when all results fit on one page.',
  'Django system checks flag invalid computed field registrations.',
]

const PREVIOUS_RELEASES: ReleaseEntry[] = [
  { version: 'v0.5.0', summary: 'Export all, HAVING filters, editable saved queries, and short share links.' },
  { version: 'v0.4.x', summary: 'Aggregations, UI redesign, pagination and saved-query fixes.' },
  { version: 'v0.3.x', summary: 'Frontend integration, model metadata, and pagination fixes.' },
]

const ROADMAP: RoadmapItem[] = []

interface HomePageProps {
  stats: HomeStats
}

export const HomePage: React.FC<HomePageProps> = ({ stats }) => (
  <div className="home-page">
    <div>
      <div className="home-eyebrow">Current Release</div>
      <div className="home-card">
        <div className="home-release-head">
          <span className="home-release-version">{CURRENT_VERSION}</span>
        </div>
        <ul className="home-release-notes">
          {CURRENT_RELEASE_NOTES.map((note) => (
            <li key={note}>{note}</li>
          ))}
        </ul>
      </div>
      <div className="home-history">
        {PREVIOUS_RELEASES.map((release) => (
          <div key={release.version} className="home-history-row">
            <span className="home-history-version">{release.version}</span>
            <span className="home-history-summary">{release.summary}</span>
          </div>
        ))}
      </div>
    </div>

    <div>
      <div className="home-eyebrow">This Environment</div>
      <div className="home-stats-grid">
        <div className="home-stat-card">
          <div className="home-stat-value">{stats.totalModels}</div>
          <div className="home-stat-label">Registered models</div>
        </div>
        <div className="home-stat-card">
          <div className="home-stat-value">{stats.totalApps}</div>
          <div className="home-stat-label">Registered apps</div>
        </div>
        <div className="home-stat-card">
          <div className="home-stat-value">{stats.queriesThisWeek}</div>
          <div className="home-stat-label">Queries run this week</div>
        </div>
        <div className="home-stat-card">
          <div className="home-stat-value">{stats.savedQueriesCount}</div>
          <div className="home-stat-label">Saved queries</div>
        </div>
      </div>
    </div>

    <div>
      <div className="home-eyebrow">Roadmap</div>
      <div className="home-card home-roadmap">
        {ROADMAP.length === 0 && (
          <div className="home-roadmap-row">
            <span className="home-roadmap-label">Nothing planned right now — ideas welcome on GitHub.</span>
          </div>
        )}
        {ROADMAP.map((item) => (
          <div key={item.label} className="home-roadmap-row">
            <span className="home-roadmap-label">{item.label}</span>
            <span className={`home-roadmap-badge${item.status === 'In progress' ? ' active' : ''}`}>
              {item.status}
            </span>
          </div>
        ))}
      </div>
    </div>
  </div>
)
