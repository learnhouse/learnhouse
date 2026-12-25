import ToolTip from '@components/Objects/StyledElements/Tooltip/Tooltip'
import { CalendarCheck, Globe, CircleNotch, DotsThreeVertical, Lock, PencilSimple, TextAlignLeft, Trash } from '@phosphor-icons/react'
import { AtlasItemMenu } from '@ee/components/Atlas/CourseAtlas'
import React from 'react'
import { Draggable, Droppable } from '@hello-pangea/dnd'
import ActivityElement from './ActivityElement'
import NewActivityButton from '../Buttons/NewActivityButton'
import { addUserGroupToChapter, deleteChapter, getChapterUserGroups, removeUserGroupFromChapter, updateChapter, updateCourseOrderStructure } from '@services/courses/chapters'
import LockPopover, { LockType } from './LockPopover'
import { revalidateTags } from '@services/utils/ts/requests'
import { useRouter } from 'next/navigation'
import { useQueryClient } from '@tanstack/react-query'
import { queryKeys } from '@lib/query/keys'
import { useLHSession } from '@components/Contexts/LHSessionContext'
import { useCourse, useCourseDispatch } from '@components/Contexts/CourseContext'
import toast from 'react-hot-toast'
import { useTranslation } from 'react-i18next'
import Link from 'next/link'
import { getUriWithOrg } from '@services/config/config'
import { normalizeRule } from '@/lib/drip'
import { outlineOrder } from '@/lib/courseOutline'
import { ROW_TOOLS } from '../../courseEditorUi'
import type { ActivitySelection } from '../useActivitySelection'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@components/ui/dropdown-menu'
import { ConfirmDialog } from '@components/Dashboard/Shared/DashKit/DashKit'
import { useRenameDraft } from '../useRenameDraft'
import { InlineNameEditor } from './InlineNameEditor'
import { InlineTextEditor } from './InlineTextEditor'
import { ChapterEmojiButton } from './ChapterEmojiButton'
import { getChapterEmoji } from '@components/Objects/Courses/ChapterEmoji/ChapterEmoji'

type ChapterElementProps = {
  chapter: any
  chapterIndex: number
  orgslug: string
  course_uuid: string
  selection: ActivitySelection
  // Auto-open the add-activity modal for this chapter (used on the first chapter
  // right after a course is created).
  autoOpenNewActivity?: boolean
}

function ChapterElement(props: ChapterElementProps) {
  const { t, i18n } = useTranslation()
  const activities = props.chapter.activities || []
  const session = useLHSession() as any;
  const access_token = session?.data?.tokens?.access_token;
  const [isRenaming, setIsRenaming] = React.useState(false)
  // What the menu was asked to edit, until it has closed.
  const editingRef = React.useRef<'name' | 'description' | null>(null)
  const [confirmDelete, setConfirmDelete] = React.useState(false)
  const renames = useRenameDraft()
  const chapterName = renames.chapterName(props.chapter.id, props.chapter.name)
  const savedDescription = String(props.chapter.description ?? '')
  const chapterDescription = renames.chapterDescription(props.chapter.id, savedDescription)
  const [isDescribing, setIsDescribing] = React.useState(false)
  const savedEmoji = getChapterEmoji(props.chapter)
  const chapterEmoji = renames.chapterEmoji(props.chapter.id, savedEmoji)
  const course = useCourse() as any;
  const dispatchCourse = useCourseDispatch() as any;
  const _withUnpublishedActivities = course ? course.withUnpublishedActivities : false
  const queryClient = useQueryClient()
  const cleanCourseUuid = (id: string) => id?.replace(/^course_/, '') ?? id

  const router = useRouter()

  const { selection } = props
  const activityIds: string[] = activities.map((a: any) => a.activity_uuid)
  const allSelected = activityIds.length > 0 && activityIds.every((id) => selection.ids.has(id))

  const deleteChapterUI = async () => {
    try {
      // The server deletes what it has in this chapter: tell it first about an
      // activity that was moved out of here and still waits for Save.
      if (course.outlineBase) {
        await updateCourseOrderStructure(props.course_uuid, outlineOrder(course.courseStructure.chapters, course.outlineBase), access_token)
      }
      // And only what is on screen may go: with anything else in it, nothing does.
      await deleteChapter(props.chapter.id, access_token, activities.map((a: any) => a.id))
      await queryClient.invalidateQueries({ queryKey: queryKeys.courses.meta(cleanCourseUuid(props.course_uuid)) })
      await revalidateTags(['courses'], props.orgslug)
      router.refresh()
    } catch (error: any) {
      toast.error(error?.status === 409 ? error.message : t('common.error_request'))
      queryClient.invalidateQueries({ queryKey: queryKeys.courses.meta(cleanCourseUuid(props.course_uuid)) })
    }
  }

  // Short label for this chapter's drip rule when the course drips content.
  const dripRule = normalizeRule(props.chapter.drip_rule)
  const dripSummary = course?.courseStructure?.drip_settings?.enabled
    ? dripRule.mode === 'date' && dripRule.release_at
      ? new Date(dripRule.release_at).toLocaleDateString(i18n.language || 'en', { month: 'short', day: 'numeric' })
      : dripRule.mode === 'delay' && dripRule.delay_days > 0
        ? t('dashboard.courses.structure.chapter_element.drip_day', { defaultValue: 'Day {{count}}', count: dripRule.delay_days })
        : null
    : null

  async function changeChapterLockType(next: LockType) {
    try {
      await updateChapter(props.chapter.id, { lock_type: next }, access_token)
      const updatedStructure = {
        ...course.courseStructure,
        chapters: course.courseStructure.chapters.map((ch: any) =>
          ch.chapter_uuid === props.chapter.chapter_uuid ? { ...ch, lock_type: next } : ch
        ),
      }
      dispatchCourse({ type: 'patchStructure', payload: { chapters: updatedStructure.chapters } })
      toast.success(t('dashboard.courses.structure.activity.toasts.update_success'))
      await queryClient.invalidateQueries({ queryKey: queryKeys.courses.meta(cleanCourseUuid(props.course_uuid)) })
      revalidateTags(['courses'], props.orgslug)
    } catch {
      toast.error(t('dashboard.courses.structure.activity.toasts.update_error'))
    }
  }

  async function fetchChapterUserGroups() {
    const groups = await getChapterUserGroups(props.chapter.chapter_uuid, access_token)
    return Array.isArray(groups) ? groups : []
  }

  async function addChapterUserGroup(usergroup_uuid: string) {
    await addUserGroupToChapter(props.chapter.chapter_uuid, usergroup_uuid, access_token)
  }

  async function removeChapterUserGroup(usergroup_uuid: string) {
    await removeUserGroupFromChapter(props.chapter.chapter_uuid, usergroup_uuid, access_token)
  }

  return (
    <Draggable
      key={props.chapter.chapter_uuid}
      draggableId={props.chapter.chapter_uuid}
      index={props.chapterIndex}
    >
      {(provided, snapshot) => (
        <div
          // One card per chapter: its name, then its activities on a white sheet.
          className={`lh-tray rounded-2xl p-1.5 ${snapshot.isDragging ? 'shadow-[0_0_0_1px_rgba(0,0,0,0.06),0_20px_40px_-16px_rgba(0,0,0,0.2)]!' : ''}`}
          key={props.chapter.chapter_uuid}
          {...provided.draggableProps}
          {...provided.dragHandleProps}
          ref={provided.innerRef}
        >
          <div className="group @container flex flex-wrap items-start justify-between gap-x-3 gap-y-1 ps-2.5 pe-1.5 pt-1.5 pb-2.5">
            <div className="flex grow basis-0 items-center gap-3 min-w-0 max-sm:basis-full @max-[440px]:basis-full">
              {/* Staged like a rename: the header Save sends it. */}
              <ChapterEmojiButton
                emoji={chapterEmoji}
                onChange={(emoji) => renames.setChapterEmoji(props.chapter.id, emoji, savedEmoji)}
              />
              <div className="min-w-0 grow">
                {isRenaming ? (
                  <InlineNameEditor
                    initial={chapterName}
                    placeholder={t('dashboard.courses.structure.chapter_element.chapter_name_placeholder')}
                    onCommit={(name) => {
                      renames.renameChapter(props.chapter.id, name, props.chapter.name)
                      setIsRenaming(false)
                    }}
                    onCancel={() => setIsRenaming(false)}
                    className="max-w-md text-base font-semibold"
                  />
                ) : (
                  <div className="flex items-center gap-1 min-w-0">
                    <h3
                      className="text-base font-semibold text-neutral-900 truncate cursor-text"
                      onDoubleClick={() => setIsRenaming(true)}
                    >
                      {chapterName}
                    </h3>
                    {renames.isChapterRenamed(props.chapter.id) && (
                      <span
                        className="w-1.5 h-1.5 rounded-full bg-amber-400 shrink-0"
                        title={t('dashboard.courses.save.unsaved')}
                        aria-label={t('dashboard.courses.save.unsaved')}
                      />
                    )}
                    <ToolTip content={t('dashboard.courses.structure.actions.rename_chapter', { defaultValue: 'Rename chapter' })} side="top">
                      <button
                        type="button"
                        onClick={() => setIsRenaming(true)}
                        aria-label={t('dashboard.courses.structure.actions.rename_chapter', { defaultValue: 'Rename chapter' })}
                        className={`h-7 w-7 flex items-center justify-center rounded-lg text-neutral-400 hover:text-neutral-700 hover:bg-neutral-100 shrink-0 max-sm:hidden @max-[440px]:hidden ${ROW_TOOLS}`}
                      >
                        <PencilSimple size={14} />
                      </button>
                    </ToolTip>
                    {!chapterDescription && !isDescribing && (
                      <button
                        type="button"
                        data-testid="chapter-add-description"
                        onClick={() => setIsDescribing(true)}
                        className={`h-7 shrink-0 rounded-lg px-2 text-xs font-medium text-neutral-500 hover:bg-neutral-100 hover:text-neutral-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-neutral-900/20 max-sm:hidden @max-[440px]:hidden ${ROW_TOOLS}`}
                      >
                        <span>{t('dashboard.courses.editor.content.add_description', 'Add a description')}</span>
                      </button>
                    )}
                  </div>
                )}
                {isDescribing ? (
                  <div className="py-1.5">
                    <InlineTextEditor
                      initial={chapterDescription}
                      placeholder={t('dashboard.courses.editor.chapter_form.description_placeholder')}
                      onCommit={(text) => {
                        renames.setChapterDescription(props.chapter.id, text, savedDescription)
                        setIsDescribing(false)
                      }}
                      onCancel={() => setIsDescribing(false)}
                    />
                  </div>
                ) : (
                  chapterDescription && (
                    <button
                      type="button"
                      data-testid="chapter-description"
                      onClick={() => setIsDescribing(true)}
                      title={t('dashboard.courses.editor.content.edit_description', 'Edit description')}
                      className="block max-w-2xl cursor-text whitespace-pre-line rounded text-start text-[13px] leading-snug text-neutral-500 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-neutral-900/20"
                    >
                      <span dir="auto">{chapterDescription}</span>
                    </button>
                  )
                )}
              </div>
            </div>
            <div className="flex h-10 items-center gap-1 max-sm:h-8 max-sm:basis-full max-sm:ps-[52px] @max-[440px]:h-8 @max-[440px]:basis-full @max-[440px]:ps-[52px]">
              {selection.active && activityIds.length > 0 ? (
                <button
                  type="button"
                  onClick={() => selection.toggleAll(activityIds)}
                  className="h-8 whitespace-nowrap rounded-lg px-2.5 text-xs font-medium text-neutral-600 transition-colors hover:bg-neutral-100 hover:text-neutral-900 max-sm:me-auto @max-[440px]:me-auto"
                >
                  <span>{t(`dashboard.courses.structure.bulk_actions.${allSelected ? 'deselect_all' : 'select_all'}`)}</span>
                </button>
              ) : (
                <span className="whitespace-nowrap pe-1.5 text-xs tabular-nums text-neutral-400 max-sm:me-auto @max-[440px]:me-auto">
                  {t('dashboard.courses.editor.content.activity_count', { count: activities.length })}
                </span>
              )}
              <span className={ROW_TOOLS}>
                <AtlasItemMenu chapter={{ uuid: props.chapter.chapter_uuid, name: chapterName, id: props.chapter.id }} />
              </span>
              {dripSummary && (
                <ToolTip content={t('dashboard.courses.structure.chapter_element.drip_tooltip', 'Release schedule: edit it in the Schedule tab')} side="top">
                  <Link
                    href={getUriWithOrg(props.orgslug, '') + `/dash/courses/course/${cleanCourseUuid(props.course_uuid)}/schedule`}
                    data-testid="chapter-drip-chip"
                    className="inline-flex items-center gap-1 h-7 px-2.5 rounded-full bg-white text-neutral-600 text-xs font-medium ring-1 ring-inset ring-neutral-200 hover:text-neutral-900 transition-colors"
                  >
                    <CalendarCheck size={12} />
                    {dripSummary}
                  </Link>
                </ToolTip>
              )}
              <LockPopover
                openClassName={ROW_TOOLS}
                lockType={(props.chapter.lock_type as LockType) || 'public'}
                onChangeLockType={changeChapterLockType}
                fetchAssignedUserGroups={fetchChapterUserGroups}
                addUserGroup={addChapterUserGroup}
                removeUserGroup={removeChapterUserGroup}
                resourceNoun="chapter"
                paid={{ courseUuid: props.course_uuid, resourceUuid: props.chapter.chapter_uuid, resourceName: props.chapter.name }}
              />
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <button
                    type="button"
                    aria-label={t('common.more_actions', 'More actions')}
                    className="h-9 w-9 sm:h-8 sm:w-8 flex items-center justify-center rounded-lg text-neutral-400 hover:text-neutral-700 hover:bg-neutral-100 transition-colors"
                  >
                    <DotsThreeVertical size={16} />
                  </button>
                </DropdownMenuTrigger>
                <DropdownMenuContent
                  align="end"
                  className="w-48"
                  // The field opens once the menu has let go of the focus.
                  onCloseAutoFocus={(e) => {
                    if (!editingRef.current) return
                    e.preventDefault()
                    if (editingRef.current === 'name') setIsRenaming(true)
                    else setIsDescribing(true)
                    editingRef.current = null
                  }}
                >
                  <DropdownMenuItem onClick={() => { editingRef.current = 'name' }}>
                    <PencilSimple size={14} />
                    <span>{t('dashboard.courses.structure.actions.rename_chapter', { defaultValue: 'Rename chapter' })}</span>
                  </DropdownMenuItem>
                  <DropdownMenuItem onClick={() => { editingRef.current = 'description' }}>
                    <TextAlignLeft size={14} data-dir-flip="" />
                    <span>
                      {chapterDescription
                        ? t('dashboard.courses.editor.content.edit_description', 'Edit description')
                        : t('dashboard.courses.editor.content.add_description', 'Add a description')}
                    </span>
                  </DropdownMenuItem>
                  <DropdownMenuSeparator />
                  <DropdownMenuItem
                    onClick={() => setConfirmDelete(true)}
                    className="text-rose-600 focus:text-rose-600 focus:bg-rose-50"
                  >
                    <Trash size={14} />
                    <span>{t('dashboard.courses.structure.modals.delete_chapter.button')}</span>
                  </DropdownMenuItem>
                </DropdownMenuContent>
              </DropdownMenu>
              <ConfirmDialog
                open={confirmDelete}
                onOpenChange={setConfirmDelete}
                title={t('dashboard.courses.structure.modals.delete_chapter.title', { name: chapterName })}
                message={t('dashboard.courses.structure.modals.delete_chapter.message')}
                confirmLabel={t('dashboard.courses.structure.modals.delete_chapter.button')}
                onConfirm={deleteChapterUI}
              />
            </div>
          </div>

          <Droppable
            key={props.chapter.chapter_uuid}
            droppableId={props.chapter.chapter_uuid}
            type="activity"
          >
            {(provided, snapshot) => (
              <div
                {...provided.droppableProps}
                ref={provided.innerRef}
                className={`lh-tray-sheet overflow-hidden rounded-xl transition-colors duration-75 ${
                  snapshot.isDraggingOver ? 'bg-neutral-50!' : ''
                }`}
              >
                {activities.length === 0 && !snapshot.isDraggingOver && (
                  <p className="flex h-[54px] items-center justify-center text-[13px] text-neutral-400">
                    {t('dashboard.courses.editor.content.empty_chapter', 'Nothing here yet')}
                  </p>
                )}
                {activities.map((activity: any, index: any) => (
                  <ActivityElement
                    key={activity.activity_uuid}
                    orgslug={props.orgslug}
                    course_uuid={props.course_uuid}
                    chapter_id={props.chapter.id}
                    chapter_name={chapterName}
                    activityIndex={index}
                    activity={activity}
                    isSelected={selection.ids.has(activity.activity_uuid)}
                    onToggleSelect={(range) => selection.toggle(activity.activity_uuid, range)}
                    selectionMode={selection.active}
                  />
                ))}
                {provided.placeholder}
              </div>
            )}
          </Droppable>
          <div className="pt-1">
            <NewActivityButton
              orgslug={props.orgslug}
              chapterId={props.chapter.id}
              autoOpen={props.autoOpenNewActivity}
            />
          </div>
        </div>
      )}
    </Draggable>
  )
}

export default ChapterElement
