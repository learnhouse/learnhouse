import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'

// Isolated file: refreshDatabaseCollation runs psql in the db service through
// dockerComposeExec, so docker.js is mocked to record each command and answer
// it from a script.
const ctl = vi.hoisted(() => ({
  calls: [] as string[],
  answer: (_cmd: string): string => '',
}))
vi.mock('../src/services/docker.js', () => ({
  dockerComposeExec: (_cwd: string, _svc: string, cmd: string) => {
    ctl.calls.push(cmd)
    return ctl.answer(cmd)
  },
  dockerComposeRun: () => '',
  composeServiceContainer: () => 'cid',
  dockerExecToFile: () => {},
  dockerComposeStop: () => {},
  dockerComposeUp: () => {},
}))

import { refreshDatabaseCollation } from '../src/commands/update-ee.js'

const LAYOUT = { appService: 'learnhouse-app', alembicCwd: '/app/api', dbService: 'db' }

describe('refreshDatabaseCollation', () => {
  let dir: string
  let warns: string[]
  let oks: string[]
  const ui = {
    log: () => {},
    ok: (m: string) => { oks.push(m) },
    warn: (m: string) => { warns.push(m) },
  }

  beforeEach(() => {
    ctl.calls = []
    ctl.answer = () => ''
    warns = []
    oks = []
    dir = fs.mkdtempSync(path.join(os.tmpdir(), 'lh-coll-'))
    fs.writeFileSync(path.join(dir, 'docker-compose.yml'), 'services:\n  db:\n    image: pgvector/pgvector:pg16\n  learnhouse-app:\n    image: app\n')
  })
  afterEach(() => {
    fs.rmSync(dir, { recursive: true, force: true })
    vi.restoreAllMocks()
  })

  it('does nothing when no database reports a changed collation version', () => {
    refreshDatabaseCollation(dir, LAYOUT, ui)
    expect(ctl.calls).toHaveLength(1)
    expect(ctl.calls[0]).toContain('pg_database_collation_actual_version')
    expect(warns).toEqual([])
  })

  it('reindexes and refreshes every database whose collation version changed', () => {
    ctl.answer = (cmd) => (cmd.includes('SELECT datname') ? 'learnhouse\ntemplate1\n' : '')
    refreshDatabaseCollation(dir, LAYOUT, ui)
    expect(ctl.calls.slice(1)).toEqual([
      expect.stringContaining('-d learnhouse -tAc "REINDEX DATABASE CONCURRENTLY learnhouse"'),
      expect.stringContaining('-d learnhouse -tAc "ALTER DATABASE learnhouse REFRESH COLLATION VERSION"'),
      expect.stringContaining('-d template1 -tAc "REINDEX DATABASE CONCURRENTLY template1"'),
      expect.stringContaining('-d template1 -tAc "ALTER DATABASE template1 REFRESH COLLATION VERSION"'),
    ])
    expect(oks).toHaveLength(2)
    expect(warns).toEqual([])
  })

  it('skips the check on Postgres versions without per-database collation versions', () => {
    ctl.answer = () => { throw new Error('column "datcollversion" does not exist') }
    refreshDatabaseCollation(dir, LAYOUT, ui)
    expect(ctl.calls).toHaveLength(1)
    expect(warns).toEqual([])
  })

  it('ignores output lines that are not database names', () => {
    ctl.answer = (cmd) => (cmd.includes('SELECT datname') ? 'a1b2c3d4e5f6 (head)\n' : '')
    refreshDatabaseCollation(dir, LAYOUT, ui)
    expect(ctl.calls).toHaveLength(1)
  })

  it('never puts an unusual database name into SQL', () => {
    ctl.answer = (cmd) => (cmd.includes('SELECT datname') ? 'My-DB;drop\n' : '')
    refreshDatabaseCollation(dir, LAYOUT, ui)
    expect(ctl.calls).toHaveLength(1)
    expect(warns[0]).toContain('Skipped database "My-DB;drop"')
  })

  it('warns with the manual commands when the reindex fails, without throwing', () => {
    vi.spyOn(console, 'error').mockImplementation(() => {})
    ctl.answer = (cmd) => {
      if (cmd.includes('SELECT datname')) return 'learnhouse\n'
      throw Object.assign(new Error('psql failed'), { stderr: 'ERROR: deadlock detected' })
    }
    expect(() => refreshDatabaseCollation(dir, LAYOUT, ui)).not.toThrow()
    expect(warns[0]).toContain('Could not rebuild the indexes of learnhouse')
    expect(warns[1]).toContain('REFRESH COLLATION VERSION')
  })

  it('leaves an external database alone', () => {
    fs.writeFileSync(path.join(dir, 'docker-compose.yml'), 'services:\n  learnhouse-app:\n    image: app\n')
    refreshDatabaseCollation(dir, LAYOUT, ui)
    expect(ctl.calls).toEqual([])
  })
})
