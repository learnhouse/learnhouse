'use client'
/*
 How an exercise went, for a page that plays blocks outside a lesson and wants
 to know (Atlas' "Challenge me"). Blocks keep no score of their own: without a
 provider nothing is reported and nothing changes.
*/
import React from 'react'

/** Called with a score from 0 to 1 when the learner finishes; again after a retry. */
export const ExperienceResultContext = React.createContext<((_score: number) => void) | null>(null)

/** Reports `score` once it is known; undefined while the exercise is being played. */
export function useReportResult(score: number | undefined) {
  const report = React.useContext(ExperienceResultContext)
  React.useEffect(() => {
    if (report && score !== undefined) report(score)
  }, [report, score])
}

const BY_STARS = [0, 0.5, 0.8, 1]

/** The share of right answers when the score line says it ("7 / 9"), else from the stars. */
export function scoreOf(stars?: 0 | 1 | 2 | 3, line?: string): number | undefined {
  if (stars === undefined) return undefined
  const parts = /^(\d+) \/ (\d+)$/.exec(line ?? '')
  return parts && Number(parts[2]) > 0 ? Math.min(1, Number(parts[1]) / Number(parts[2])) : BY_STARS[stars]
}
