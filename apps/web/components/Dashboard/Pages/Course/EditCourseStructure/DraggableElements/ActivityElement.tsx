import Modal from '@components/Objects/StyledElements/Modal/Modal'
import ToolTip from '@components/Objects/StyledElements/Tooltip/Tooltip'
import EditVideoActivityModal from '@components/Objects/Modals/Activities/Edit/EditVideoActivityModal'
import EditDocumentActivityModal from '@components/Objects/Modals/Activities/Edit/EditDocumentActivityModal'
import EditScormActivityModal from '@components/Objects/Modals/Activities/Edit/EditScormActivityModal'
import { getUriWithOrg } from '@services/config/config'
import {
  addUserGroupToActivity,
  getActivityUserGroups,
  removeUserGroupFromActivity,
  updateActivity,
} from '@services/courses/activities'
import { revalidateTags } from '@services/utils/ts/requests'
import LockPopover, { LockType } from './LockPopover'
import { Eye, EyeSlash, File, PencilSimpleLine, Globe, DotsSixVertical, CircleNotch, DotsThreeVertical, Lightning, Package, PencilSimple, Trash, VideoCamera } from '@phosphor-icons/react'
import { useLHSession } from '@components/Contexts/LHSessionContext'
import Link from 'next/link'
import { useRouter } from 'next/navigation'
import { prefetchActivityEditor } from '@components/Objects/Editor/editorPrefetch'
import React, { useEffect, useState } from 'react'
import { Draggable } from '@hello-pangea/dnd'
import { useQueryClient } from '@tanstack/react-query'
import { queryKeys } from '@lib/query/keys'
import { getAssignmentFromActivityUUID } from '@services/courses/assignments'
import { useOrg } from '@components/Contexts/OrgContext'
import { useCourse, useCourseDispatch } from '@components/Contexts/CourseContext'
import toast from 'react-hot-toast'
import { useTranslation } from 'react-i18next'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@components/ui/dropdown-menu'
import { useActivityPeek } from '@components/Objects/Activities/ActivityPreview/ActivityPeek'
import { useActivitySidePanel } from '@components/Objects/Activities/ActivityPreview/ActivitySidePanel'
import { AtlasItemMenu } from '@ee/components/Atlas/CourseAtlas'
import { ROW_TOOLS, SelectBox } from '../../courseEditorUi'
import { activityDisplay } from '../../activityDisplay'
import { ConfirmDialog } from '@components/Dashboard/Shared/DashKit/DashKit'
import { removeActivity } from '../removeActivity'
import { useRenameDraft } from '../useRenameDraft'
import { InlineNameEditor } from './InlineNameEditor'
import { ItemEmojiButton } from './ChapterEmojiButton'
import { getItemEmoji } from '@components/Objects/Courses/ChapterEmoji/ChapterEmoji'
import { useModalFormHost } from '@components/Objects/Modals/Activities/activityFormKit'
import dynamic from 'next/dynamic'

// Play activities link an EE play (`@ee` is a stub in open-source builds).
const PlayActivityEditModal = dynamic(() => import('@ee/components/Plays/course/PlayActivityEditModal'), { ssr: false })

type ActivitiyElementProps = {
  orgslug: string
  activity: any
  activityIndex: any
  course_uuid: string
  chapter_id?: number
  chapter_name?: string
  isSelected?: boolean
  onToggleSelect?: (_range?: boolean) => void
  selectionMode?: boolean
}

function ActivityElement(props: ActivitiyElementProps) {
  const { t } = useTranslation()
  const session = useLHSession() as any;
  const access_token = session?.data?.tokens?.access_token;
  const [isRenaming, setIsRenaming] = React.useState(false)
  const renamingRef = React.useRef(false)
  const renames = useRenameDraft()
  // One host is enough: only one edit modal can be open at a time.
  const editHost = useModalFormHost()
  const activityName = renames.activityName(props.activity.activity_uuid, props.activity.name)
  const savedEmoji = getItemEmoji(props.activity)
  const [isPublishing, setIsPublishing] = React.useState<boolean>(false)
  const [deleteModalOpen, setDeleteModalOpen] = React.useState(false)
  const [editVideoModalOpen, setEditVideoModalOpen] = React.useState(false)
  const [editDocumentModalOpen, setEditDocumentModalOpen] = React.useState(false)
  const [editScormModalOpen, setEditScormModalOpen] = React.useState(false)
  const [editPlayModalOpen, setEditPlayModalOpen] = React.useState(false)
  const activityUUID = props.activity.activity_uuid
  const org = useOrg() as any;
  const course = useCourse() as any;
  const dispatchCourse = useCourseDispatch() as any;
  const _withUnpublishedActivities = course ? course.withUnpublishedActivities : false
  const queryClient = useQueryClient()
  const cleanCourseUuid = (id: string) => id?.replace(/^course_/, '') ?? id

  // Assignment UUID for edit link
  const [assignmentUUID, setAssignmentUUID] = useState('');
  useEffect(() => {
    if (props.activity.activity_type === 'TYPE_ASSIGNMENT') {
      getAssignmentFromActivityUUID(props.activity.activity_uuid, access_token).then((result) => {
        if (result?.data?.assignment_uuid) {
          setAssignmentUUID(result.data.assignment_uuid.replace('assignment_', ''))
        }
      })
    }
  }, [props.activity, course])

  async function deleteActivityUI() {
    const toast_loading = toast.loading(t('dashboard.courses.structure.activity.toasts.deleting'))
    const deleted = await removeActivity(props.activity, access_token).catch(() => false)
    if (!deleted) {
      toast.dismiss(toast_loading)
      toast.error(t('dashboard.courses.structure.activity.toasts.delete_error'))
      return
    }
    const updatedStructure = {
      ...course.courseStructure,
      chapters: course.courseStructure.chapters.map((ch: any) => ({
        ...ch,
        activities: ch.activities.filter((a: any) => a.activity_uuid !== props.activity.activity_uuid),
      })),
    }
    // Server-confirmed: patch without touching other unsaved edits.
    dispatchCourse({ type: 'patchStructure', payload: { chapters: updatedStructure.chapters } })
    queryClient.invalidateQueries({ queryKey: queryKeys.courses.meta(cleanCourseUuid(props.course_uuid)) })
    toast.dismiss(toast_loading)
    toast.success(t('dashboard.courses.structure.activity.toasts.delete_success'))
    revalidateTags(['courses'], props.orgslug)
  }

  async function changeLockType(next: LockType) {
    try {
      const result = await updateActivity({ lock_type: next }, activityUUID, access_token)
      if (result.success === false) {
        toast.error(t('dashboard.courses.structure.activity.toasts.update_error'))
        return
      }
      const updatedStructure = {
        ...course.courseStructure,
        chapters: course.courseStructure.chapters.map((ch: any) => ({
          ...ch,
          activities: ch.activities.map((a: any) =>
            a.activity_uuid === activityUUID ? { ...a, lock_type: next } : a
          ),
        })),
      }
      dispatchCourse({ type: 'patchStructure', payload: { chapters: updatedStructure.chapters } })
      toast.success(t('dashboard.courses.structure.activity.toasts.update_success'))
      await queryClient.invalidateQueries({ queryKey: queryKeys.courses.meta(cleanCourseUuid(props.course_uuid)) })
      revalidateTags(['courses'], props.orgslug)
    } catch {
      toast.error(t('dashboard.courses.structure.activity.toasts.update_error'))
    }
  }

  async function fetchActivityUserGroups() {
    const groups = await getActivityUserGroups(activityUUID, access_token)
    return Array.isArray(groups) ? groups : []
  }

  async function addActivityUserGroup(usergroup_uuid: string) {
    await addUserGroupToActivity(activityUUID, usergroup_uuid, access_token)
  }

  async function removeActivityUserGroup(usergroup_uuid: string) {
    await removeUserGroupFromActivity(activityUUID, usergroup_uuid, access_token)
  }

  async function changePublicStatus() {
    const newPublished = !props.activity.published
    setIsPublishing(true)
    try {
      const result = await updateActivity(
        { published: newPublished },
        props.activity.activity_uuid,
        access_token
      )
      if (result.success) {
        const updatedStructure = {
          ...course.courseStructure,
          chapters: course.courseStructure.chapters.map((ch: any) => ({
            ...ch,
            activities: ch.activities.map((a: any) =>
              a.activity_uuid === props.activity.activity_uuid
                ? { ...a, published: newPublished }
                : a
            ),
          })),
        }
        dispatchCourse({ type: 'patchStructure', payload: { chapters: updatedStructure.chapters } })
        toast.success(t('dashboard.courses.structure.activity.toasts.update_success'))
        await queryClient.invalidateQueries({ queryKey: queryKeys.courses.meta(cleanCourseUuid(props.course_uuid)) })
        revalidateTags(['courses'], props.orgslug)
      } else {
        toast.error(t('dashboard.courses.structure.activity.toasts.update_error'))
      }
    } catch {
      toast.error(t('dashboard.courses.structure.activity.toasts.update_error'))
    } finally {
      setIsPublishing(false)
    }
  }

  const { displayNameKey, Icon: TypeIcon, fallback } = activityDisplay(
    props.activity.activity_type,
    props.activity.activity_sub_type
  )
  const typeKey = `dashboard.courses.structure.activity.types.${displayNameKey}`
  const typeLabel = fallback ? t(typeKey, fallback) : t(typeKey)

  const router = useRouter()
  const editHref = props.activity.activity_type === 'TYPE_DYNAMIC'
    ? getUriWithOrg(org?.slug || props.orgslug, '') +
      `/course/${course?.courseStructure.course_uuid.replace('course_', '')}/activity/${props.activity.activity_uuid.replace('activity_', '')}/edit`
    : props.activity.activity_type === 'TYPE_ASSIGNMENT'
    ? getUriWithOrg(org?.slug || props.orgslug, '') + `/dash/assignments/${assignmentUUID}`
    : props.activity.activity_type === 'TYPE_LIVE_SESSION' && props.activity.content?.live_session_uuid
    ? getUriWithOrg(org?.slug || props.orgslug, '') +
      `/dash/live-sessions/session/${String(props.activity.content.live_session_uuid).replace(/^livesession_/, '')}/general`
    : null

  const previewHref = getUriWithOrg(props.orgslug, '') +
    `/course/${props.course_uuid.replace('course_', '')}/activity/${props.activity.activity_uuid.replace('activity_', '')}`

  const sidePanel = useActivitySidePanel()
  // Resting on the row shows what is in the activity.
  const peek = useActivityPeek(
    {
      activity: props.activity,
      title: activityName,
      type: typeLabel,
      Icon: TypeIcon,
      emoji: renames.activityEmoji(props.activity.activity_uuid, savedEmoji),
      href: previewHref,
    },
    isRenaming || props.selectionMode,
  )

  return (
    <Draggable
      key={props.activity.activity_uuid}
      draggableId={props.activity.activity_uuid}
      index={props.activityIndex}
    >
      {(provided, snapshot) => (
        <div
          className={`group @container relative flex flex-wrap sm:flex-nowrap items-center gap-x-3 gap-y-1 min-h-[54px] py-1.5 ps-4 pe-2 w-full text-neutral-500 transition-colors ${
            snapshot.isDragging
              ? 'rounded-xl bg-white shadow-xl ring-1 ring-neutral-900/10 z-drag-overlay'
              : `border-b border-neutral-200/50 last:border-b-0 ${props.isSelected || sidePanel.shownId === props.activity.activity_uuid ? 'lh-row-picked' : 'hover:bg-neutral-50'} ${props.selectionMode ? 'cursor-pointer select-none' : ''}`
          }`}
          // While picking, the whole row is the checkbox.
          onClick={(e) => {
            if (!props.selectionMode || (e.target as HTMLElement).closest('button, a, input, [role=dialog], [role=menu]')) return
            props.onToggleSelect?.(e.shiftKey)
          }}
          {...peek.row}
          {...provided.draggableProps}
          ref={provided.innerRef}
          style={{ ...provided.draggableProps.style }}
        >
          <div
            {...provided.dragHandleProps}
            className={`absolute inset-y-0 start-0 flex w-5 items-center justify-center cursor-grab active:cursor-grabbing text-neutral-400 hover:text-neutral-600 touch-none ${ROW_TOOLS}`}
          >
            <DotsSixVertical size={14} />
          </div>

          {/* Its place in the chapter; a checkbox under the pointer */}
          <div className="relative flex size-6 shrink-0 items-center justify-center">
            {!props.selectionMode && (
              <span className="text-xs font-medium tabular-nums text-neutral-400 transition-opacity duration-150 group-hover:opacity-0 group-has-[:focus-visible]:opacity-0 [@media(hover:none)]:opacity-0">
                {props.activityIndex + 1}
              </span>
            )}
            <SelectBox
              checked={!!props.isSelected}
              onClick={(e) => { e.stopPropagation(); props.onToggleSelect?.(e.shiftKey) }}
              className={`absolute inset-0 m-auto ${props.selectionMode ? '' : ROW_TOOLS}`}
            />
          </div>

          {/* Emoji (staged like a rename) or type icon */}
          <ItemEmojiButton
            size="row"
            icon={TypeIcon}
            emoji={renames.activityEmoji(props.activity.activity_uuid, savedEmoji)}
            onChange={(emoji) => renames.setActivityEmoji(props.activity.activity_uuid, emoji, savedEmoji)}
          />

          {/* Name, with the type under it. It has the row to itself until the
              tools show up over its end. */}
          <div className={`flex-1 min-w-0 ${props.selectionMode ? '' : 'sm:group-hover:pe-26 sm:group-has-[:focus-visible]:pe-26 sm:[@media(hover:none)]:pe-26'}`}>
          <div className="flex items-center gap-2 min-w-0">
            {isRenaming ? (
              <InlineNameEditor
                initial={activityName}
                placeholder={t('dashboard.courses.structure.activity.name_placeholder')}
                onCommit={(name) => {
                  renames.renameActivity(props.activity.activity_uuid, name, props.activity.name)
                  setIsRenaming(false)
                }}
                onCancel={() => setIsRenaming(false)}
                className="text-sm font-medium flex-1"
              />
            ) : (
              <>
                <p
                  className="text-sm font-medium text-neutral-800 truncate cursor-default"
                  onDoubleClick={() => {
                    peek.cancel()
                    setIsRenaming(true)
                  }}
                >
                  {activityName}
                </p>
                {renames.isActivityRenamed(props.activity.activity_uuid) && (
                  <span
                    className="w-1.5 h-1.5 rounded-full bg-amber-400 shrink-0"
                    title={t('dashboard.courses.save.unsaved')}
                    aria-label={t('dashboard.courses.save.unsaved')}
                  />
                )}
              </>
            )}
          </div>
            {!isRenaming && <p className="truncate text-xs text-neutral-400">{typeLabel}</p>}
          </div>

          {props.selectionMode && (
            <span className="ms-auto flex shrink-0 items-center gap-1.5 pe-3 text-xs font-medium text-neutral-500">
              <span className={`size-1.5 rounded-full ${props.activity.published ? 'bg-emerald-500' : 'bg-amber-500'}`} aria-hidden="true" />
              <span>
                {props.activity.published
                  ? t('dashboard.courses.structure.activity.status.published')
                  : t('dashboard.courses.structure.activity.status.draft')}
              </span>
            </span>
          )}

          {/* Tools on hover, then the status; under the name on phones */}
          {!props.selectionMode && (
            <div className="relative flex items-center gap-1 flex-shrink-0 min-w-0 ms-auto max-sm:basis-full max-sm:ps-20">
              <div className={`flex items-center gap-0.5 max-sm:order-1 max-sm:ms-auto sm:absolute sm:end-full sm:inset-y-0 ${ROW_TOOLS}`}>
              <AtlasItemMenu
                activity={{
                  uuid: props.activity.activity_uuid,
                  name: activityName,
                  type: props.activity.activity_type,
                  chapter: props.chapter_name ? { name: props.chapter_name, id: props.chapter_id } : undefined,
                }}
              />
              {props.activity.activity_type === 'TYPE_VIDEO' ? (
                <Modal
                  isDialogOpen={editVideoModalOpen}
                  onOpenChange={() => setEditVideoModalOpen(!editVideoModalOpen)}
                  size="lg"
                  icon={<VideoCamera size={16} />}
                  dialogTitle={t('dashboard.courses.structure.activity.edit_modals.video_title')}
                  dialogDescription={t('dashboard.courses.structure.activity.edit_modals.video_description')}
                  preventClose={editHost.submitting}
                  footer={editHost.footer(() => setEditVideoModalOpen(false), t('common.cancel'))}
                  dialogContent={editHost.wrap(
                    <EditVideoActivityModal
                      activity={props.activity}
                      courseUuid={props.course_uuid}
                      orgSlug={props.orgslug}
                      onClose={() => setEditVideoModalOpen(false)}
                    />
                  )}
                  dialogTrigger={
                    <button
                      className="h-9 w-9 sm:h-8 sm:w-8 flex items-center justify-center rounded-lg text-neutral-400 hover:text-neutral-700 hover:bg-neutral-100 transition-colors"
                      title={t('dashboard.courses.structure.activity.edit_modals.video_button')}
                    >
                      <PencilSimpleLine size={15} />
                    </button>
                  }
                />
              ) : props.activity.activity_type === 'TYPE_DOCUMENT' ? (
                <Modal
                  isDialogOpen={editDocumentModalOpen}
                  onOpenChange={() => setEditDocumentModalOpen(!editDocumentModalOpen)}
                  size="md"
                  icon={<File size={16} />}
                  dialogTitle={t('dashboard.courses.structure.activity.edit_modals.document_title')}
                  dialogDescription={t('dashboard.courses.structure.activity.edit_modals.document_description')}
                  preventClose={editHost.submitting}
                  footer={editHost.footer(() => setEditDocumentModalOpen(false), t('common.cancel'))}
                  dialogContent={editHost.wrap(
                    <EditDocumentActivityModal
                      activity={props.activity}
                      courseUuid={props.course_uuid}
                      orgSlug={props.orgslug}
                      onClose={() => setEditDocumentModalOpen(false)}
                    />
                  )}
                  dialogTrigger={
                    <button
                      className="h-9 w-9 sm:h-8 sm:w-8 flex items-center justify-center rounded-lg text-neutral-400 hover:text-neutral-700 hover:bg-neutral-100 transition-colors"
                      title={t('dashboard.courses.structure.activity.edit_modals.document_button')}
                    >
                      <PencilSimpleLine size={15} />
                    </button>
                  }
                />
              ) : props.activity.activity_type === 'TYPE_SCORM' ? (
                <Modal
                  isDialogOpen={editScormModalOpen}
                  onOpenChange={() => setEditScormModalOpen(!editScormModalOpen)}
                  size="md"
                  icon={<Package size={16} />}
                  dialogTitle={t('dashboard.courses.structure.activity.edit_modals.scorm_title')}
                  dialogDescription={t('dashboard.courses.structure.activity.edit_modals.scorm_description')}
                  preventClose={editHost.submitting}
                  footer={editHost.footer(() => setEditScormModalOpen(false), t('common.cancel'))}
                  dialogContent={editHost.wrap(
                    <EditScormActivityModal
                      activity={props.activity}
                      courseUuid={props.course_uuid}
                      orgSlug={props.orgslug}
                      onClose={() => setEditScormModalOpen(false)}
                    />
                  )}
                  dialogTrigger={
                    <button
                      className="h-9 w-9 sm:h-8 sm:w-8 flex items-center justify-center rounded-lg text-neutral-400 hover:text-neutral-700 hover:bg-neutral-100 transition-colors"
                      title={t('dashboard.courses.structure.activity.edit_modals.scorm_button')}
                    >
                      <PencilSimpleLine size={15} />
                    </button>
                  }
                />
              ) : props.activity.activity_type === 'TYPE_PLAY' ? (
                <Modal
                  isDialogOpen={editPlayModalOpen}
                  onOpenChange={() => setEditPlayModalOpen(!editPlayModalOpen)}
                  size="lg"
                  icon={<Lightning size={16} />}
                  dialogTitle={t('play_activity.edit_title', 'Play activity')}
                  dialogDescription={t('play_activity.edit_description', 'The play learners run in this lesson. Passing it completes the activity.')}
                  preventClose={editHost.submitting}
                  footer={editHost.footer(() => setEditPlayModalOpen(false), t('common.cancel'))}
                  dialogContent={editHost.wrap(
                    <PlayActivityEditModal
                      activity={props.activity}
                      courseUuid={props.course_uuid}
                      orgSlug={props.orgslug}
                      onClose={() => setEditPlayModalOpen(false)}
                    />
                  )}
                  dialogTrigger={
                    <button
                      className="h-9 w-9 sm:h-8 sm:w-8 flex items-center justify-center rounded-lg text-neutral-400 hover:text-neutral-700 hover:bg-neutral-100 transition-colors"
                      title={t('play_activity.edit_button', 'Edit play activity')}
                    >
                      <PencilSimpleLine size={15} />
                    </button>
                  }
                />
              ) : editHref ? (
                <ToolTip
                  content={props.activity.activity_type === 'TYPE_ASSIGNMENT'
                    ? t('dashboard.courses.structure.actions.edit_assignment')
                    : props.activity.activity_type === 'TYPE_LIVE_SESSION'
                    ? t('dashboard.courses.structure.actions.manage_live_session')
                    : t('dashboard.courses.structure.actions.edit_page')}
                  side="top"
                >
                  <Link
                    href={editHref}
                    onMouseEnter={() => props.activity.activity_type === 'TYPE_DYNAMIC' && prefetchActivityEditor(router, editHref)}
                    onFocus={() => props.activity.activity_type === 'TYPE_DYNAMIC' && prefetchActivityEditor(router, editHref)}
                    target="_blank"
                    className="h-9 w-9 sm:h-8 sm:w-8 flex items-center justify-center rounded-lg text-neutral-400 hover:text-neutral-700 hover:bg-neutral-100 transition-colors"
                  >
                    <PencilSimpleLine size={15} />
                  </Link>
                </ToolTip>
              ) : (
                <div className="h-9 w-9 sm:h-8 sm:w-8" />
              )}
              <ToolTip content={t('dashboard.courses.structure.actions.preview_activity')} side="top">
                <Link
                  href={previewHref}
                  // Marks it as a link that never leaves the editor: no
                  // unsaved-changes question, no loading bar.
                  target="_blank"
                  aria-pressed={sidePanel.shownId === props.activity.activity_uuid}
                  // Beside the outline, live; a new tab stays a new tab.
                  onClick={(e) => {
                    if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return
                    e.preventDefault()
                    if (sidePanel.shownId === props.activity.activity_uuid) sidePanel.close()
                    else sidePanel.open({ activity: props.activity, courseUuid: props.course_uuid, title: activityName, type: typeLabel, Icon: TypeIcon, emoji: renames.activityEmoji(props.activity.activity_uuid, savedEmoji), href: previewHref })
                  }}
                  className="h-9 w-9 sm:h-8 sm:w-8 flex items-center justify-center rounded-lg text-neutral-400 hover:text-neutral-700 hover:bg-neutral-100 transition-colors"
                >
                  <Eye size={15} />
                </Link>
              </ToolTip>
              </div>
              <LockPopover
                openClassName={`max-sm:order-1 ${ROW_TOOLS}`}
                lockType={(props.activity.lock_type as LockType) || 'public'}
                onChangeLockType={changeLockType}
                fetchAssignedUserGroups={fetchActivityUserGroups}
                addUserGroup={addActivityUserGroup}
                removeUserGroup={removeActivityUserGroup}
                resourceNoun="activity"
                paid={{ courseUuid: props.course_uuid, resourceUuid: props.activity.activity_uuid, resourceName: props.activity.name }}
              />
              <button
                onClick={changePublicStatus}
                disabled={isPublishing}
                title={props.activity.published
                  ? t('dashboard.courses.structure.actions.unpublish')
                  : t('dashboard.courses.structure.actions.publish')}
                className={`flex items-center gap-1.5 h-7 px-2 rounded-lg text-xs font-medium sm:@min-[420px]:min-w-[92px] sm:ms-1 transition-colors disabled:cursor-not-allowed ${
                  props.activity.published
                    ? 'text-neutral-500 hover:bg-neutral-100 hover:text-neutral-800'
                    : 'bg-amber-50 text-amber-700 hover:bg-amber-100'
                }`}
              >
                {isPublishing ? (
                  <CircleNotch size={10} className="animate-spin" />
                ) : (
                  <span className={`size-1.5 rounded-full ${props.activity.published ? 'bg-emerald-500' : 'bg-amber-500'}`} aria-hidden="true" />
                )}
                <span className="sm:@max-[420px]:hidden">
                  {props.activity.published
                    ? t('dashboard.courses.structure.activity.status.published')
                    : t('dashboard.courses.structure.activity.status.draft')}
                </span>
              </button>
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <button
                    aria-label={t('common.more_actions', 'More actions')}
                    className="max-sm:order-2 h-9 w-9 sm:h-8 sm:w-8 flex items-center justify-center rounded-lg text-neutral-400 hover:text-neutral-700 hover:bg-neutral-100 transition-colors"
                  >
                    <DotsThreeVertical size={16} />
                  </button>
                </DropdownMenuTrigger>
                <DropdownMenuContent
                  align="end"
                  className="w-48"
                  // The name field opens once the menu has let go of the focus.
                  onCloseAutoFocus={(e) => {
                    if (!renamingRef.current) return
                    e.preventDefault()
                    renamingRef.current = false
                    setIsRenaming(true)
                  }}
                >
                  <DropdownMenuItem onClick={() => { renamingRef.current = true }}>
                    <PencilSimple size={14} />
                    <span>{t('dashboard.courses.structure.actions.rename')}</span>
                  </DropdownMenuItem>
                  <DropdownMenuSeparator />
                  <DropdownMenuItem onClick={changePublicStatus} disabled={isPublishing}>
                    {props.activity.published ? <EyeSlash size={14} /> : <Globe size={14} />}
                    <span>
                      {props.activity.published
                        ? t('dashboard.courses.structure.actions.unpublish')
                        : t('dashboard.courses.structure.actions.publish')}
                    </span>
                  </DropdownMenuItem>
                  <DropdownMenuSeparator />
                  <DropdownMenuItem
                    onClick={(e) => {
                      e.preventDefault()
                      setDeleteModalOpen(true)
                    }}
                    className="text-rose-600 focus:text-rose-600 focus:bg-rose-50"
                  >
                    <Trash size={14} />
                    <span>{t('dashboard.courses.structure.bulk_actions.delete')}</span>
                  </DropdownMenuItem>
                </DropdownMenuContent>
              </DropdownMenu>
            </div>
          )}

          {/* Controlled: the dropdown item unmounts with the menu. */}
          <ConfirmDialog
            open={deleteModalOpen}
            onOpenChange={setDeleteModalOpen}
            title={t('dashboard.courses.structure.modals.delete_activity.title', { name: activityName })}
            message={t('dashboard.courses.structure.modals.delete_activity.message')}
            confirmLabel={t('dashboard.courses.structure.modals.delete_activity.button')}
            onConfirm={deleteActivityUI}
          />
        </div>
      )}
    </Draggable>
  )
}

export default ActivityElement
