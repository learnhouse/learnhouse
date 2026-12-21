'use client'
import React from 'react'
import { useLHSession } from '../LHSessionContext'
import { getAPIUrl } from '@services/config/config'
import { apiFetch } from '@services/utils/ts/requests'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { queryKeys } from '@/lib/query/keys'

const AI_GRADING_POLL_MS = 2000

/** Whether the AI is grading the learner's hand-in right now. */
export function isAIGrading(submission: unknown): boolean {
    return Array.isArray(submission) && submission[0]?.ai_grading === true
}

export const AssignmentSubmissionContext = React.createContext({})
export const AssignmentTaskSubmissionsContext = React.createContext<Record<string, any> | null>(null)

function AssignmentSubmissionProvider({ children, assignment_uuid }: { children: React.ReactNode, assignment_uuid: string }) {
    const session = useLHSession() as any
    const accessToken = session?.data?.tokens?.access_token

    const { data: assignmentSubmission } = useQuery({
        queryKey: queryKeys.assignments.submission(assignment_uuid),
        queryFn: () => apiFetch(`${getAPIUrl()}assignments/${assignment_uuid}/submissions/me`, accessToken),
        enabled: !!(assignment_uuid && accessToken),
        staleTime: 60_000,
        // The AI grades a hand-in in seconds: show the score as it lands.
        refetchInterval: (query) => (isAIGrading(query.state.data) ? AI_GRADING_POLL_MS : false),
    })

    const queryClient = useQueryClient()
    const aiGrading = isAIGrading(assignmentSubmission)
    const wasGrading = React.useRef(false)
    React.useEffect(() => {
        if (wasGrading.current && !aiGrading) {
            // The scores per task, the answers a grade unlocks and the course's progress came with it.
            queryClient.invalidateQueries({ queryKey: queryKeys.assignments.taskSubmission(assignment_uuid) })
            queryClient.invalidateQueries({ queryKey: queryKeys.assignments.tasks(assignment_uuid) })
            queryClient.invalidateQueries({ queryKey: queryKeys.assignments.detail(assignment_uuid) })
            queryClient.invalidateQueries({ queryKey: ['trail'] })
        }
        wasGrading.current = aiGrading
    }, [aiGrading, assignment_uuid, queryClient])

    // Single batch fetch of every per-task submission for this user. Replaces
    // N per-task /submissions/me calls that each Task*Object used to make.
    const { data: taskSubmissionsMap } = useQuery({
        queryKey: queryKeys.assignments.taskSubmission(assignment_uuid),
        queryFn: () => apiFetch(`${getAPIUrl()}assignments/${assignment_uuid}/tasks/submissions/me`, accessToken),
        enabled: !!(assignment_uuid && accessToken),
        staleTime: 60_000,
    })

    return (
        <AssignmentSubmissionContext.Provider value={assignmentSubmission}>
            <AssignmentTaskSubmissionsContext.Provider value={taskSubmissionsMap ?? null}>
                {children}
            </AssignmentTaskSubmissionsContext.Provider>
        </AssignmentSubmissionContext.Provider>
    )
}

export function useAssignmentSubmission() {
    return React.useContext(AssignmentSubmissionContext)
}

export function useAssignmentTaskSubmissions() {
    return React.useContext(AssignmentTaskSubmissionsContext)
}

export default AssignmentSubmissionProvider