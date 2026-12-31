'use client'
import { useAssignments } from '@components/Contexts/Assignments/AssignmentContext'
import { useAssignmentSubmission } from '@components/Contexts/Assignments/AssignmentSubmissionContext'
import {
  useAssignmentsTask,
  useAssignmentsTaskDispatch,
} from '@components/Contexts/Assignments/AssignmentsTaskContext'
import { useLHSession } from '@components/Contexts/LHSessionContext'
import AssignmentBoxUI from '@components/Objects/Activities/Assignment/AssignmentBoxUI'
import { answerInputClass, answerKeyPanelClass, promptTextClass } from '@components/Objects/Activities/Assignment/assignmentUI'
import {
  getAssignmentTask,
  getAssignmentTaskSubmissionsMe,
  getAssignmentTaskSubmissionsUser,
  handleAssignmentTaskSubmission,
  updateAssignmentTask,
} from '@services/courses/assignments'
import { getErrorMessage } from '@services/utils/ts/errorMessage'
import { orFailed } from '@services/utils/ts/requests'
import { CheckCircle, Plus, X, XCircle } from '@phosphor-icons/react'
import React, { useEffect, useState } from 'react'
import toast from 'react-hot-toast'
import { useTranslation } from 'react-i18next'
import RichText from '@components/Objects/RichText/RichText'
import RichTextField from '@components/Objects/RichText/RichTextField'
import { useQueryClient } from '@tanstack/react-query'
import { queryKeys } from '@/lib/query/keys'
import { applyManualGrade } from './applyManualGrade'
import { isFeatureAvailable } from '@services/plans/plans'

// 'manual' is a written answer: nothing to match, the AI grader or a teacher reads it.
type MatchMode = 'exact' | 'case_insensitive' | 'contains' | 'regex' | 'manual'

type ShortAnswerContents = {
  prompt: string
  correct_answers: string[]
  match_mode: MatchMode
  explanation?: string
}

type TaskShortAnswerObjectProps = {
  view: 'teacher' | 'student' | 'grading'
  assignmentTaskUUID?: string
  user_id?: string
  onGraded?: () => void
}

const DEFAULT_CONTENTS: ShortAnswerContents = {
  prompt: '',
  correct_answers: [''],
  match_mode: 'case_insensitive',
  explanation: '',
}

// NOTE: the student's answer is NOT checked in the browser. Grading runs
// server-side via _check_short_answer in assignments.py so students can't
// tamper with the grade via DevTools and so the "save draft" pattern works
// (save repeatedly without giving away whether the answer is correct).

function normalizeContents(raw: any): ShortAnswerContents {
  return {
    prompt: raw?.prompt ?? '',
    correct_answers:
      Array.isArray(raw?.correct_answers) && raw.correct_answers.length > 0
        ? raw.correct_answers
        : [''],
    match_mode: (raw?.match_mode as MatchMode) ?? 'case_insensitive',
    explanation: raw?.explanation ?? '',
  }
}

// Did the answer key actually reach the client?
//
// The API strips `correct_answers` from the task payload whenever the student
// isn't allowed to see it yet, notably while retry attempts remain (see
// _student_may_see_answer_key; max_retries=0 means unlimited, so it never
// reveals). The client can't re-derive that rule (it has no attempt_number
// here), so `showCorrectAnswers` can be true while the key is absent. In that
// state normalizeContents defaults to [''], which defeats the `length > 0`
// guard and renders an "Accepted answers" panel holding one blank chip.
// Capture presence from the RAW payload, before defaults apply.
function hasAnswerKey(raw: any): boolean {
  return Array.isArray(raw?.correct_answers) && raw.correct_answers.length > 0
}

function TaskShortAnswerObject({
  view,
  assignmentTaskUUID,
  user_id,
  onGraded,
}: TaskShortAnswerObjectProps) {
  const { t } = useTranslation()
  const session = useLHSession() as any
  const access_token = session?.data?.tokens?.access_token
  const assignmentTaskState = useAssignmentsTask() as any
  const assignmentTaskStateHook = useAssignmentsTaskDispatch() as any
  const assignment = useAssignments() as any
  const queryClient = useQueryClient()
  // Student-only reveal: after the submission is GRADED and the teacher
  // opted into showing correct answers, inline the accepted answer list
  // next to the student's input.
  const assignmentSubmission = useAssignmentSubmission() as any
  const submissionIsGraded = Array.isArray(assignmentSubmission)
    && assignmentSubmission.length > 0
    && assignmentSubmission[0].submission_status === 'GRADED'
  // Handed in (SUBMITTED) or graded: answers can no longer be saved, so
  // they can't be edited either; typing would only look like it worked.
  const answersLocked = submissionIsGraded || (Array.isArray(assignmentSubmission)
    && assignmentSubmission.length > 0
    && assignmentSubmission[0].submission_status === 'SUBMITTED');
  const showCorrectAnswers = view === 'student'
    && submissionIsGraded
    && !!assignment?.assignment_object?.show_correct_answers

  const [contents, setContents] = useState<ShortAnswerContents>(DEFAULT_CONTENTS)
  // Tracks whether the server actually sent the answer key (see hasAnswerKey).
  const [answerKeyPresent, setAnswerKeyPresent] = useState(false)
  // The server applies a third reveal condition the client can't reproduce, so
  // the opt-in gate alone isn't enough; only reveal when the key is really here.
  const revealAnswerKey = showCorrectAnswers && answerKeyPresent
  const written = contents.match_mode === 'manual'
  // A written answer's key is its model answer, withheld by the same server rule.
  const revealModelAnswer = showCorrectAnswers && written && !!contents.explanation
  const [studentAnswer, setStudentAnswer] = useState<string>('')
  const [initialAnswer, setInitialAnswer] = useState<string>('')
  // Hydration race guard: once the learner starts typing, don't let a late
  // loadOwnSubmission response clobber their in-progress edit.
  const interactedRef = React.useRef(false)

  const [userSubmissions, setUserSubmissions] = useState<any>(null)
  const [userSubmissionObject, setUserSubmissionObject] = useState<any>(null)
  const [assignmentTaskOutsideProvider, setAssignmentTaskOutsideProvider] =
    useState<any>(null)

  // --- TEACHER VIEW: load existing contents into local state ------------
  useEffect(() => {
    if (view === 'teacher' && assignmentTaskState?.assignmentTask?.contents) {
      const c = assignmentTaskState.assignmentTask.contents
      if (c.prompt !== undefined || Array.isArray(c.correct_answers)) {
        /* eslint-disable react-hooks/set-state-in-effect */
        setContents(normalizeContents(c))
        setAnswerKeyPresent(hasAnswerKey(c))
        /* eslint-enable react-hooks/set-state-in-effect */
      }
    }
  }, [view, assignmentTaskState])

  // --- STUDENT / GRADING VIEW: load task definition + user submission ---
  async function loadTaskDefinition() {
    if (!assignmentTaskUUID) return
    const res = await getAssignmentTask(assignmentTaskUUID, access_token)
    if (res.success) {
      setAssignmentTaskOutsideProvider(res.data)
      if (res.data.contents) {
        setContents(normalizeContents(res.data.contents))
        setAnswerKeyPresent(hasAnswerKey(res.data.contents))
      }
    }
  }

  async function loadOwnSubmission() {
    if (!assignmentTaskUUID) return
    const res = await getAssignmentTaskSubmissionsMe(
      assignmentTaskUUID,
      assignment.assignment_object.assignment_uuid,
      access_token
    )
    if (res.success && res.data) {
      setUserSubmissions(res.data)
      const saved = res.data.task_submission?.answer ?? ''
      // The interaction guard has to be checked HERE, after the await, not
      // before it. If the learner starts typing during the round trip, a
      // pre-await check still lets the late response overwrite their text AND
      // reset the dirty baseline, so auto-save never fires and the answer is
      // silently lost at submit time. Always adopt the submission row + the
      // saved baseline (a save must target the right row, and the baseline is
      // what makes the draft look dirty), but keep their in-progress text.
      setInitialAnswer(saved)
      if (!interactedRef.current) {
        setStudentAnswer(saved)
      }
    }
  }

  async function loadUserSubmission() {
    if (!assignmentTaskUUID || !user_id) return
    const res = await getAssignmentTaskSubmissionsUser(
      assignmentTaskUUID,
      user_id,
      assignment.assignment_object.assignment_uuid,
      access_token
    )
    if (res.success && res.data) {
      setUserSubmissions(res.data)
      setUserSubmissionObject(res.data)
      const saved = res.data.task_submission?.answer ?? ''
      setStudentAnswer(saved)
      setInitialAnswer(saved)
    }
  }

  useEffect(() => {
    /* eslint-disable react-hooks/set-state-in-effect */
    if (view === 'student') {
      loadTaskDefinition()
      loadOwnSubmission()
    } else if (view === 'grading') {
      loadTaskDefinition()
      loadUserSubmission()
    }
    /* eslint-enable react-hooks/set-state-in-effect */
  }, [view, assignmentTaskUUID, assignment, access_token])

  // --- SAVE (teacher) ---
  async function saveFC() {
    if (!assignmentTaskState?.assignmentTask?.assignment_task_uuid) return
    // Drop empty correct_answers so the teacher can't accidentally save a
    // task with one all-blank entry that would never match.
    const cleanedAnswers = contents.correct_answers
      .map((a) => a.trim())
      .filter((a) => a.length > 0)
    if (!written && cleanedAnswers.length === 0) {
      toast.error(t('dashboard.assignments.editor.task_editor.short_answer.no_answers_error'))
      return
    }
    const updatedContents: ShortAnswerContents = {
      ...contents,
      correct_answers: written ? [] : cleanedAnswers,
    }
    const res = await orFailed(updateAssignmentTask(
      { contents: updatedContents },
      assignmentTaskState.assignmentTask.assignment_task_uuid,
      assignment.assignment_object.assignment_uuid,
      access_token
    ))
    if (res.success) {
      assignmentTaskStateHook({ type: 'reload' })
      toast.success(t('dashboard.assignments.editor.toasts.task_updated'))
    } else {
      toast.error(getErrorMessage(res.data?.detail, t('dashboard.assignments.editor.toasts.task_update_error')))
    }
  }

  // --- SAVE PROGRESS (student) ---
  // Matches the QUIZ / FORM pattern: just persist the student's answer. We
  // deliberately send grade=0 and no feedback; the actual grading happens
  // server-side when the student submits the whole assignment for grading
  // (which triggers _server_verified_task_grade in the backend), or when
  // the teacher clicks "Set final grade" in the EvaluateAssignment modal.
  // This lets the student save drafts without being told whether they got
  // it right, and prevents client-side tampering (the backend re-grades
  // from the stored answer no matter what the client sends).
  async function submitFC(opts?: { silent?: boolean }) {
    if (!assignmentTaskUUID) return true
    const values = {
      assignment_task_submission_uuid:
        userSubmissions?.assignment_task_submission_uuid || null,
      task_submission: {
        answer: studentAnswer,
      },
      grade: 0,
      task_submission_grade_feedback: '',
    }
    const res = await handleAssignmentTaskSubmission(
      values,
      assignmentTaskUUID,
      assignment.assignment_object.assignment_uuid,
      access_token
    )
    if (res.success) {
      setUserSubmissions(res.data)
      setInitialAnswer(studentAnswer)
      // Keep the shared batch task-submissions cache in step with what we just
      // persisted. It has a 60s staleTime, so without this a remount re-hydrates
      // the page-load snapshot and overwrites answers the learner already saved.
      // Patching (rather than invalidating) avoids a refetch on every ~1s
      // silent auto-save.
      const taskUUID = assignmentTaskUUID
      queryClient.setQueryData(
        queryKeys.assignments.taskSubmission(assignment.assignment_object.assignment_uuid),
        (prev: any) => (prev ? { ...prev, [taskUUID]: res.data } : prev)
      )
      if (!opts?.silent) toast.success(t('dashboard.assignments.editor.toasts.task_saved'))
      return true
    } else {
      if (!opts?.silent) toast.error(t('dashboard.assignments.editor.toasts.task_save_error'))
      return false
    }
  }

  // --- TEACHER helpers ---
  function addAnswer() {
    setContents((prev) => ({
      ...prev,
      correct_answers: [...prev.correct_answers, ''],
    }))
  }

  function removeAnswer(index: number) {
    setContents((prev) => ({
      ...prev,
      correct_answers: prev.correct_answers.filter((_, i) => i !== index),
    }))
  }

  function updateAnswer(index: number, value: string) {
    setContents((prev) => ({
      ...prev,
      correct_answers: prev.correct_answers.map((a, i) => (i === index ? value : a)),
    }))
  }

  // --- GRADING helpers ---
  const gradedPassed = userSubmissionObject?.grade > 0

  async function gradeCustomFC(grade: number, feedback?: string) {
    if (!userSubmissions) return
    await applyManualGrade({
      grade,
      feedback,
      maxPoints:
        assignmentTaskOutsideProvider?.max_grade_value ||
        assignmentTaskState?.assignmentTask?.max_grade_value ||
        100,
      assignmentTaskUUID,
      assignmentUUID: assignment.assignment_object.assignment_uuid,
      accessToken: access_token,
      username: session?.data?.user?.username,
      assignmentTaskSubmissionUUID: userSubmissions.assignment_task_submission_uuid,
      taskSubmissionPayload: userSubmissions.task_submission,
      onSuccess: () => { loadUserSubmission(); onGraded?.(); },
    })
  }

  return (
    <AssignmentBoxUI
      type="short"
      view={view}
      saveFC={saveFC}
      submitFC={submitFC}
      taskUUID={assignmentTaskUUID}
      gradeCustomFC={gradeCustomFC}
      currentPoints={userSubmissionObject?.grade}
      currentFeedback={userSubmissionObject?.task_submission_grade_feedback}
      maxPoints={
        assignmentTaskOutsideProvider?.max_grade_value ||
        assignmentTaskState?.assignmentTask?.max_grade_value
      }
      dirtyValue={studentAnswer}
      savedValue={initialAnswer}
    >
      <div className="flex flex-col space-y-4">
        {/* === TEACHER VIEW === */}
        {view === 'teacher' && (
          <>
            <div className="flex flex-col space-y-1">
              <label className="text-xs font-semibold text-slate-500">
                {t('dashboard.assignments.editor.task_editor.short_answer.prompt_label')}
              </label>
              <RichTextField text={contents.prompt} textClassName="px-3 py-2 text-sm border border-gray-200 rounded-md bg-white">
                <textarea
                  value={contents.prompt}
                  onChange={(e) =>
                    setContents((prev) => ({ ...prev, prompt: e.target.value }))
                  }
                  placeholder={t(
                    'dashboard.assignments.editor.task_editor.short_answer.prompt_placeholder'
                  )}
                  rows={2}
                  className="block w-full px-3 py-2 text-sm border border-gray-200 rounded-md bg-white resize-y"
                />
              </RichTextField>
            </div>

            <div className="flex flex-col space-y-1">
              <label className="text-xs font-semibold text-slate-500">
                {t('dashboard.assignments.editor.task_editor.short_answer.match_mode_label')}
              </label>
              <select
                value={contents.match_mode}
                onChange={(e) =>
                  setContents((prev) => ({
                    ...prev,
                    match_mode: e.target.value as MatchMode,
                  }))
                }
                className="px-3 py-1.5 text-sm border border-gray-200 rounded-md bg-white"
              >
                <option value="case_insensitive">
                  {t('dashboard.assignments.editor.task_editor.short_answer.match_modes.case_insensitive')}
                </option>
                <option value="exact">
                  {t('dashboard.assignments.editor.task_editor.short_answer.match_modes.exact')}
                </option>
                <option value="contains">
                  {t('dashboard.assignments.editor.task_editor.short_answer.match_modes.contains')}
                </option>
                <option value="regex">
                  {t('dashboard.assignments.editor.task_editor.short_answer.match_modes.regex')}
                </option>
                <option value="manual">
                  {t(isFeatureAvailable('ai') ? 'dashboard.assignments.editor.task_editor.short_answer.match_modes.manual' : 'dashboard.assignments.editor.task_editor.short_answer.match_modes.manual_basic')}
                </option>
              </select>
            </div>

            {!written && <div className="flex flex-col space-y-2">
              <div className="flex items-center justify-between">
                <label className="text-xs font-semibold text-slate-500">
                  {t('dashboard.assignments.editor.task_editor.short_answer.answers_label')}
                </label>
                <button
                  onClick={addAnswer}
                  type="button"
                  className="flex items-center space-x-1 text-xs font-semibold text-emerald-600 hover:text-emerald-700"
                >
                  <Plus size={14} />
                  <span>{t('dashboard.assignments.editor.task_editor.short_answer.add_answer')}</span>
                </button>
              </div>
              {contents.correct_answers.map((answer, index) => (
                <div key={index} className="flex items-center space-x-2">
                  <input
                    value={answer}
                    onChange={(e) => updateAnswer(index, e.target.value)}
                    placeholder={t(
                      'dashboard.assignments.editor.task_editor.short_answer.answer_placeholder'
                    )}
                    className="flex-1 px-3 py-1.5 text-sm border border-gray-200 rounded-md bg-white"
                  />
                  {contents.correct_answers.length > 1 && (
                    <button
                      type="button"
                      onClick={() => removeAnswer(index)}
                      className="w-7 h-7 flex items-center justify-center rounded-md bg-slate-100 text-slate-400 hover:bg-red-100 hover:text-red-500"
                    >
                      <X size={13} />
                    </button>
                  )}
                </div>
              ))}
            </div>}

            <div className="flex flex-col space-y-1">
              <label className="text-xs font-semibold text-slate-500">
                {t(written ? 'dashboard.assignments.editor.task_editor.short_answer.model_answer_label' : 'dashboard.assignments.editor.task_editor.short_answer.explanation_label')}
              </label>
              <RichTextField text={contents.explanation} textClassName="px-3 py-2 text-sm border border-gray-200 rounded-md bg-white">
                <textarea
                  value={contents.explanation ?? ''}
                  onChange={(e) =>
                    setContents((prev) => ({ ...prev, explanation: e.target.value }))
                  }
                  placeholder={t(
                    written
                      ? isFeatureAvailable('ai')
                        ? 'dashboard.assignments.editor.task_editor.short_answer.model_answer_placeholder'
                        : 'dashboard.assignments.editor.task_editor.short_answer.model_answer_placeholder_basic'
                      : 'dashboard.assignments.editor.task_editor.short_answer.explanation_placeholder'
                  )}
                  rows={written ? 5 : 2}
                  className="block w-full px-3 py-2 text-sm border border-gray-200 rounded-md bg-white resize-y"
                />
              </RichTextField>
            </div>
          </>
        )}

        {/* === STUDENT VIEW === */}
        {/* No Correct/Incorrect banner here: saving is just persisting a
            draft. The student learns their grade after the whole assignment
            is submitted + graded (visible in the activity header badge). */}
        {view === 'student' && (
          <>
            {contents.prompt && (
              <p className={promptTextClass}><RichText text={contents.prompt} /></p>
            )}
            {written ? (
              <textarea
                value={studentAnswer}
                onChange={(e) => { if (!answersLocked) { interactedRef.current = true; setStudentAnswer(e.target.value) } }}
                readOnly={answersLocked}
                rows={6}
                placeholder={t(
                  'dashboard.assignments.editor.task_editor.short_answer.your_answer_placeholder'
                )}
                className={`${answerInputClass} resize-y`}
              />
            ) : (
              <input
                value={studentAnswer}
                onChange={(e) => { if (!answersLocked) { interactedRef.current = true; setStudentAnswer(e.target.value) } }}
                readOnly={answersLocked}
                placeholder={t(
                  'dashboard.assignments.editor.task_editor.short_answer.your_answer_placeholder'
                )}
                className={answerInputClass}
              />
            )}
            {revealModelAnswer && (
              <div className={answerKeyPanelClass}>
                <div className="flex items-center space-x-1.5 text-xs font-semibold text-emerald-700">
                  <CheckCircle size={13} />
                  <span>{t('dashboard.assignments.editor.task_editor.short_answer.model_answer')}</span>
                </div>
                <p className="text-sm text-emerald-900/80 whitespace-pre-wrap"><RichText text={contents.explanation} /></p>
              </div>
            )}
            {/* No answer-key panel at all when the key was withheld; the
                learner still sees their own answer and their score. A panel
                holding one blank chip would be worse than nothing. */}
            {revealAnswerKey && !written && (
              <div className={answerKeyPanelClass}>
                <div className="flex items-center space-x-1.5 text-xs font-semibold text-emerald-700">
                  <CheckCircle size={13} />
                  <span>{t('dashboard.assignments.editor.task_editor.short_answer.accepted_answers_label')}</span>
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {contents.correct_answers.map((answer, i) => (
                    <span
                      key={i}
                      className="px-2 py-0.5 text-xs font-medium bg-white text-emerald-700 rounded-md"
                    >
                      {answer}
                    </span>
                  ))}
                </div>
                {contents.explanation && (
                  <p className="text-xs text-emerald-800/80 mt-1 whitespace-pre-wrap"><RichText text={contents.explanation} /></p>
                )}
              </div>
            )}
          </>
        )}

        {/* === GRADING VIEW === */}
        {view === 'grading' && (
          <>
            {contents.prompt && (
              <p className="text-sm text-slate-700 whitespace-pre-wrap"><RichText text={contents.prompt} /></p>
            )}
            <div className="flex flex-col space-y-1">
              <label className="text-xs font-semibold text-slate-500">
                {t('dashboard.assignments.editor.task_editor.short_answer.student_answer_label')}
              </label>
              <div className="px-3 py-2 text-sm bg-gray-50 border border-gray-200 rounded-md whitespace-pre-wrap break-words">
                {studentAnswer || (
                  <span className="text-gray-400 italic">
                    {t('dashboard.assignments.editor.task_editor.short_answer.no_answer')}
                  </span>
                )}
              </div>
            </div>
            {written && contents.explanation && (
              <div className="flex flex-col space-y-1">
                <label className="text-xs font-semibold text-slate-500">
                  {t('dashboard.assignments.editor.task_editor.short_answer.model_answer')}
                </label>
                <p className="text-sm text-slate-600 whitespace-pre-wrap"><RichText text={contents.explanation} /></p>
              </div>
            )}
            {!written && <div className="flex flex-col space-y-1">
              <label className="text-xs font-semibold text-slate-500">
                {t('dashboard.assignments.editor.task_editor.short_answer.accepted_answers_label')}
              </label>
              <div className="flex flex-wrap gap-1.5">
                {contents.correct_answers.map((answer, i) => (
                  <span
                    key={i}
                    className="px-2 py-0.5 text-xs font-medium bg-emerald-100 text-emerald-700 rounded-md"
                  >
                    {answer}
                  </span>
                ))}
              </div>
            </div>}
            {/* A written answer has a grade, not a right or wrong. */}
            {!written && <div
              className={`flex items-center space-x-2 p-2.5 rounded-md text-xs font-semibold ${
                gradedPassed
                  ? 'bg-emerald-50 text-emerald-700 border border-emerald-200'
                  : 'bg-rose-50 text-rose-700 border border-rose-200'
              }`}
            >
              {gradedPassed ? <CheckCircle size={14} /> : <XCircle size={14} />}
              <span>
                {gradedPassed
                  ? t('dashboard.assignments.editor.task_editor.short_answer.correct')
                  : t('dashboard.assignments.editor.task_editor.short_answer.incorrect')}
              </span>
            </div>}
          </>
        )}
      </div>
    </AssignmentBoxUI>
  )
}

export default TaskShortAnswerObject
