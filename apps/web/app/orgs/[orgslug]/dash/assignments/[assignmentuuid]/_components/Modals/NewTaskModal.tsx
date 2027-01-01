import { useAssignmentsTaskDispatch } from '@components/Contexts/Assignments/AssignmentsTaskContext';
import { useLHSession } from '@components/Contexts/LHSessionContext';
import { createAssignmentTask } from '@services/courses/assignments'
import { getErrorMessage } from '@services/utils/ts/errorMessage'
import { orFailed } from '@services/utils/ts/requests'
import {
  Code,
  FileArrowUp,
  Hash,
  ListChecks,
  PencilSimple,
  TextAa,
} from '@phosphor-icons/react'
import React from 'react'
import { ModalChoice, ModalChoices, type ChoicePattern, type ChoiceTone } from '@components/Objects/StyledElements/Modal/ModalChoices'
import toast from 'react-hot-toast';
import { useQueryClient } from '@tanstack/react-query';
import { queryKeys } from '@/lib/query/keys';
import { useTranslation } from 'react-i18next';
import { useLHAnalytics, AnalyticsEvent } from '@services/analytics';

type TaskTypeConfig = {
  value: string
  Icon: React.ElementType
  labelKey: string
  descKey: string
  tone: ChoiceTone
  pattern: ChoicePattern
}

const TASK_TYPES: TaskTypeConfig[] = [
  {
    value: 'QUIZ',
    Icon: ListChecks,
    labelKey: 'dashboard.assignments.editor.task_types.quiz.title',
    descKey: 'dashboard.assignments.editor.task_types.quiz.description',
    tone: 'sky',
    pattern: 'dots',
  },
  {
    value: 'FILE_SUBMISSION',
    Icon: FileArrowUp,
    labelKey: 'dashboard.assignments.editor.task_types.file_submission.title',
    descKey: 'dashboard.assignments.editor.task_types.file_submission.description',
    tone: 'violet',
    pattern: 'diagonal',
  },
  {
    value: 'FORM',
    Icon: TextAa,
    labelKey: 'dashboard.assignments.editor.task_types.form.title',
    descKey: 'dashboard.assignments.editor.task_types.form.description',
    tone: 'rose',
    pattern: 'ruled',
  },
  {
    value: 'CODE',
    Icon: Code,
    labelKey: 'dashboard.assignments.editor.task_types.code.title',
    descKey: 'dashboard.assignments.editor.task_types.code.description',
    tone: 'emerald',
    pattern: 'grid',
  },
  {
    value: 'SHORT_ANSWER',
    Icon: PencilSimple,
    labelKey: 'dashboard.assignments.editor.task_types.short_answer.title',
    descKey: 'dashboard.assignments.editor.task_types.short_answer.description',
    tone: 'cyan',
    pattern: 'waves',
  },
  {
    value: 'NUMBER_ANSWER',
    Icon: Hash,
    labelKey: 'dashboard.assignments.editor.task_types.number_answer.title',
    descKey: 'dashboard.assignments.editor.task_types.number_answer.description',
    tone: 'amber',
    pattern: 'plus',
  },
]

function NewTaskModal({ closeModal, assignment_uuid }: any) {
  const { t } = useTranslation()
  const session = useLHSession() as any;
  const access_token = session?.data?.tokens?.access_token;
  const assignmentTaskStateHook = useAssignmentsTaskDispatch() as any
  const queryClient = useQueryClient()
  const { track } = useLHAnalytics('dashboard')
  const [creating, setCreating] = React.useState(false)

  function showReminderToast() {
    // Check if the reminder has already been shown using sessionStorage
    if (sessionStorage.getItem("TasksReminderShown") !== "true") {
      setTimeout(() => {
        toast(t('dashboard.assignments.editor.toasts.reminder'),
          { icon: '✋', duration: 10000, style: { minWidth: 600 } });
        // Mark the reminder as shown in sessionStorage
        sessionStorage.setItem("TasksReminderShown", "true");
      }, 3000);
    }
  }

  async function createTask(type: string) {
    const task_object = {
      title: t('dashboard.assignments.editor.untitled_task'),
      description: "",
      hint: "",
      reference_file: "",
      assignment_type: type,
      contents: {},
      max_grade_value: 100,
    }
    const existingTasks = queryClient.getQueryData<any[]>(queryKeys.assignments.tasks(assignment_uuid))
    setCreating(true)
    const res = await orFailed(createAssignmentTask(task_object, assignment_uuid, access_token))
    setCreating(false)
    if (!res.success) {
      toast.error(getErrorMessage(res.data?.detail, t('dashboard.assignments.editor.toasts.task_save_error')))
      return
    }
    toast.success(t('dashboard.assignments.editor.toasts.task_created'))
    track(AnalyticsEvent.AssignmentTaskCreated, {
      task_type: type,
      existing_task_count: Array.isArray(existingTasks) ? existingTasks.length : 0,
    })
    showReminderToast()
    queryClient.invalidateQueries({ queryKey: queryKeys.assignments.tasks(assignment_uuid) })
    assignmentTaskStateHook({ type: 'setSelectedAssignmentTaskUUID', payload: res.data.assignment_task_uuid })
    closeModal(false)
  }

  return (
    <ModalChoices className="sm:grid-cols-3">
      {TASK_TYPES.map((type) => (
        <ModalChoice
          key={type.value}
          icon={type.Icon}
          tone={type.tone}
          pattern={type.pattern}
          title={t(type.labelKey)}
          description={t(type.descKey)}
          disabled={creating}
          onClick={() => createTask(type.value)}
        />
      ))}
    </ModalChoices>
  )
}

export default NewTaskModal
