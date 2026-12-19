import { NodeViewProps, NodeViewWrapper } from '@tiptap/react'
import React from 'react'
import { Resizable } from 're-resizable'
import {
  Image as ImageIcon,
  DownloadSimple,
  TextAlignLeft,
  TextAlignCenter,
  TextAlignRight,
  ArrowsOut,
  ArrowsClockwise,
  ArrowsHorizontal,
  LinkSimple,
  Trash,
  TextT,
  Warning,
} from '@phosphor-icons/react'
import toast from 'react-hot-toast'
import { getActivityBlockMediaDirectory, hasMediaIds } from '@services/media/media'
import { useOrg } from '@components/Contexts/OrgContext'
import { useCourse } from '@components/Contexts/CourseContext'
import { useEditorProvider } from '@components/Contexts/Editor/EditorContext'
import { useLHSession } from '@components/Contexts/LHSessionContext'
import Modal from '@components/Objects/StyledElements/Modal/Modal'
import { useTranslation } from 'react-i18next'
import AIImageButton from '@components/Objects/AI/AIImageButton'
import {
  BlockChrome,
  BlockPopover,
  BlockToolbarButton,
  BlockToolbarDivider,
  CommitInput,
  Segmented,
  SettingsField,
} from '../../Blocks/ui/BlockChrome'
import BlockCaption from '../../Blocks/ui/BlockCaption'
import MediaSourcePicker from '../../Blocks/ui/MediaSourcePicker'
import { useBlockUpload } from '../../Blocks/media/useBlockUpload'
import { acceptFor } from '../../Blocks/media/mediaKinds'
import { fetchRemoteFile, UrlImportError } from '../../Blocks/media/urlImport'
import { normalizeUserUrl } from '../../Blocks/embeds/embedProviders'
import { libraryMediaNodeAttrs } from '../../Blocks/media/librarySnapshot'
import { uploadErrorText } from '../../Blocks/media/uploadMessages'
import { deleteBlock, pickFile, replaceBlock } from '../../Blocks/nodeViewUtils'
import {
  IMAGE_FRAMES,
  IMAGE_WIDTH_PRESETS,
  imageFrameClasses,
  imageNeedsAlt,
  imageWidthPresetOf,
  resolveImageView,
  safeHref,
  type ImageFrame,
} from '../../Blocks/schema/blockAttrs'

const UNSPLASH_UTM = '?utm_source=LearnHouse&utm_medium=referral'
const withUtm = (url?: string | null) => (url ? `${url}${UNSPLASH_UTM}` : '')

const linkHost = (href: string) => {
  try {
    return new URL(href).hostname || href
  } catch {
    return href
  }
}

const ALIGN_CLASS = { left: 'items-start', center: 'items-center', right: 'items-end' } as const

function ImageBlockComponent(props: NodeViewProps) {
  const { t } = useTranslation()
  const org = useOrg() as any
  const course = useCourse() as any
  const editorState = useEditorProvider() as any
  const session = useLHSession() as any
  const access_token = session?.data?.tokens?.access_token
  const isEditable = editorState.isEditable
  const attrs = props.node.attrs
  const activity = (props.extension.options as any).activity

  // Everything shown comes from the node attrs (the shared document), so undo
  // and collaborators' edits show up. Only transient UI lives in React state.
  const view = resolveImageView(attrs)
  // Editor Plus frame; 'none' keeps the old image classes untouched.
  const frame = imageFrameClasses(view.frame)
  const blockObject = attrs.blockObject
  const [isModalOpen, setIsModalOpen] = React.useState(false)
  const [linkOpen, setLinkOpen] = React.useState(false)
  const [altOpen, setAltOpen] = React.useState(false)
  const [widthOpen, setWidthOpen] = React.useState(false)

  const upload = useBlockUpload({
    kind: 'image',
    activityUuid: activity?.activity_uuid,
    accessToken: access_token,
    onUploaded: (object) => {
      // A fresh upload replaces any remote (Unsplash/AI/link) source.
      props.updateAttributes({
        blockObject: object,
        unsplash_url: null,
        unsplash_photographer_name: null,
        unsplash_photographer_url: null,
        unsplash_photo_url: null,
        size: attrs.size ?? { width: 560 },
      })
    },
  })

  const unsplashUrl: string | null = attrs.unsplash_url || null
  const unsplashPhotographerName: string | null = attrs.unsplash_photographer_name || null
  const unsplashPhotographerUrl: string | null = attrs.unsplash_photographer_url || null
  const unsplashPhotoUrl: string | null = attrs.unsplash_photo_url || null

  const fileId = blockObject?.content
    ? `${blockObject.content.file_id}.${blockObject.content.file_format}`
    : null

  // Ids passed at configure() time win: the Org/Course contexts may still be
  // loading (or absent on the student page). Until every id is known the
  // builder returns undefined and no <img> request is made.
  const extOptions = props.extension.options as any
  const orgUuid: string | undefined = extOptions.orgUuid || org?.org_uuid || course?.courseStructure?.org_uuid
  const courseUuid: string | undefined = extOptions.courseUuid || course?.courseStructure?.course_uuid
  const blockActivityUuid = blockObject?.content?.activity_uuid || activity?.activity_uuid
  const uploadedImageUrl = blockObject?.content && hasMediaIds(orgUuid, courseUuid, blockActivityUuid, blockObject.block_uuid)
    ? getActivityBlockMediaDirectory(
        orgUuid,
        courseUuid,
        blockActivityUuid,
        blockObject.block_uuid,
        fileId || '',
        'imageBlock'
      ) || null
    : null

  const imageUrl = unsplashUrl || uploadedImageUrl

  const handleDownload = () => {
    if (!fileId || !uploadedImageUrl) return
    const link = document.createElement('a')
    link.href = uploadedImageUrl
    link.download = `image-${blockObject?.block_uuid || 'download'}.${blockObject?.content.file_format || 'jpg'}`
    link.setAttribute('download', '')
    link.setAttribute('target', '_blank')
    link.setAttribute('rel', 'noopener noreferrer')
    document.body.appendChild(link)
    link.click()
    document.body.removeChild(link)
  }

  // Remote (generated or linked) images are stored under the same
  // `unsplash_url` attr the renderer already reads; no photographer credit.
  const setRemoteImage = (url: string) => {
    props.updateAttributes({
      blockObject: null,
      unsplash_url: url,
      unsplash_photographer_name: '',
      unsplash_photographer_url: '',
      unsplash_photo_url: '',
      size: attrs.size ?? { width: 560 },
    })
  }

  const importFromUrl = async (input: string): Promise<string | void> => {
    const url = normalizeUserUrl(input)
    if (!url) return uploadErrorText(t, { code: 'url' })
    try {
      const file = await fetchRemoteFile(url, 'image')
      upload.start(file)
    } catch (err) {
      if (err instanceof UrlImportError && err.code === 'blocked') {
        // The site won't let us copy the file; show it from the link instead.
        setRemoteImage(url)
        toast(t('editor.blocks_v2.image_linked', 'This site blocks copying, so the image is shown from its link.'))
        return
      }
      if (err instanceof UrlImportError) return uploadErrorText(t, { code: err.code, kind: 'image', error: err.message })
      return uploadErrorText(t, { code: 'server', error: (err as any)?.message })
    }
  }

  const unsplashCredit = unsplashUrl && unsplashPhotographerName ? (
    <p className="mt-2 text-[11px] text-neutral-500">
      Photo by{' '}
      <a
        href={withUtm(unsplashPhotographerUrl) || withUtm(unsplashPhotoUrl)}
        target="_blank"
        rel="noopener noreferrer"
        className="underline hover:text-neutral-700"
      >
        {unsplashPhotographerName}
      </a>
      {' '}on{' '}
      <a
        href={`https://unsplash.com/${UNSPLASH_UTM}`}
        target="_blank"
        rel="noopener noreferrer"
        className="underline hover:text-neutral-700"
      >
        Unsplash
      </a>
    </p>
  ) : null

  const viewerModal = imageUrl ? (
    <Modal
      isDialogOpen={isModalOpen}
      onOpenChange={setIsModalOpen}
      dialogTitle={view.caption || t('editor.blocks.image_block.viewer_title')}
      minWidth="lg"
      minHeight="lg"
      dialogContent={
        <div className="w-full flex flex-col items-center justify-center">
          <img
            src={imageUrl}
            alt={view.alt}
            className="max-w-full max-h-[80vh] object-contain rounded-lg shadow-lg"
          />
          {unsplashCredit}
        </div>
      }
    />
  ) : null

  // ─── Learner view: the image only, as before, plus caption/link/alt ───
  if (!isEditable) {
    if (!imageUrl) return null
    const viewFrameStyle: React.CSSProperties = { width: view.width, maxWidth: '100%' }
    // On a phone, anything sized like a picture (not an icon or logo) spans the
    // column; a few pixels short of full width just reads as a mistake there.
    const phoneFullWidth = typeof view.width === 'number' && view.width >= 240 ? 'max-md:!w-full' : ''
    const img = (
      <img
        src={imageUrl}
        alt={view.alt}
        onClick={() => {
          // On touch screens tapping the picture opens the viewer, since the
          // hover controls never show there. A linked image follows its link.
          if (!view.href && view.lightbox && window.matchMedia('(hover: none)').matches) setIsModalOpen(true)
        }}
        className={`${frame.img} max-w-full h-auto w-full`}
      />
    )
    return (
      <>
        <NodeViewWrapper className="block-image w-full">
          <div className={`w-full flex flex-col ${ALIGN_CLASS[view.alignment]}`}>
            <div className={`relative group ${phoneFullWidth}${frame.box ? ` ${frame.box}` : ''}`} style={viewFrameStyle} data-frame={view.frame === 'none' ? undefined : view.frame}>
              {view.href ? (
                <a
                  href={view.href}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="block"
                  // Without alt text the link would have no name at all.
                  aria-label={view.alt ? undefined : view.caption || linkHost(view.href)}
                >
                  {img}
                </a>
              ) : (
                img
              )}
              {view.lightbox && (
                <div className="absolute top-2 end-2 flex gap-1 opacity-0 group-hover:opacity-100 transition-opacity">
                  <button
                    onClick={() => setIsModalOpen(true)}
                    className="p-2 outline-none bg-black/50 hover:bg-black/70 rounded-lg transition-colors"
                    title={t('editor.blocks.image_block.expand_image')}
                  >
                    <ArrowsOut weight="duotone" className="w-4 h-4 text-white" />
                  </button>
                  {blockObject && (
                    <button
                      onClick={handleDownload}
                      className="p-2 outline-none bg-black/50 hover:bg-black/70 rounded-lg transition-colors"
                      title={t('editor.blocks.image_block.download_image')}
                    >
                      <DownloadSimple weight="duotone" className="w-4 h-4 text-white" />
                    </button>
                  )}
                </div>
              )}
            </div>
            {unsplashCredit && (
              <div className={phoneFullWidth} style={viewFrameStyle}>
                {unsplashCredit}
              </div>
            )}
            <BlockCaption value={view.caption} editable={false} className={phoneFullWidth} style={viewFrameStyle} />
          </div>
        </NodeViewWrapper>
        {view.lightbox && viewerModal}
      </>
    )
  }

  // ─── Editor: empty ───
  // (An uploaded image whose URL can't be built yet is not empty: don't offer
  // the picker, just wait for the ids.)
  if (!imageUrl && !blockObject?.content) {
    return (
      <NodeViewWrapper className="block-image w-full">
        <BlockChrome tone="media"
          selected={props.selected}
          label={<><ImageIcon size={11} weight="bold" />{t('editor.blocks.image')}</>}
          toolbar={
            <BlockToolbarButton label={t('common.delete', 'Delete')} tone="danger" onClick={() => deleteBlock(props)}>
              <Trash size={14} />
            </BlockToolbarButton>
          }
        >
          <MediaSourcePicker
            kind="image"
            icon={<ImageIcon size={20} weight="duotone" />}
            title={t('editor.blocks_v2.image_title', 'Add an image')}
            onFile={(f) => upload.start(f)}
            onUrl={importFromUrl}
            urlPlaceholder={t('editor.blocks_v2.image_link_placeholder', 'Paste an image link…')}
            onLibrarySelect={(r) => replaceBlock(props as any, { type: 'blockLibrary', attrs: libraryMediaNodeAttrs(r) })}
            extra={
              <AIImageButton
                variant="chip"
                onSelect={setRemoteImage}
                onSelectFile={(file) => {
                  upload.start(file)
                }}
              />
            }
            task={upload.task}
            rejection={upload.rejection}
            onCancel={upload.cancel}
            onRetry={upload.retry}
            onDismiss={upload.dismiss}
          />
        </BlockChrome>
      </NodeViewWrapper>
    )
  }

  // ─── Editor: image ───
  const setAlignment = (alignment: 'left' | 'center' | 'right') => props.updateAttributes({ alignment })
  const widthPreset = imageWidthPresetOf(attrs)
  const replacing = upload.task

  const toolbar = (
    <>
      <BlockToolbarButton label={t('editor.blocks.common.align_left')} active={view.alignment === 'left'} onClick={() => setAlignment('left')}>
        <TextAlignLeft size={14} />
      </BlockToolbarButton>
      <BlockToolbarButton label={t('editor.blocks.common.align_center')} active={view.alignment === 'center'} onClick={() => setAlignment('center')}>
        <TextAlignCenter size={14} />
      </BlockToolbarButton>
      <BlockToolbarButton label={t('editor.blocks.common.align_right')} active={view.alignment === 'right'} onClick={() => setAlignment('right')}>
        <TextAlignRight size={14} />
      </BlockToolbarButton>
      <BlockToolbarDivider />
      <BlockPopover
        open={widthOpen}
        onOpenChange={setWidthOpen}
        title={t('editor.blocks.common.size', 'Size')}
        width={300}
        trigger={
          <BlockToolbarButton label={t('editor.blocks.common.size', 'Size')}>
            <ArrowsHorizontal size={14} />
          </BlockToolbarButton>
        }
      >
        <Segmented
          ariaLabel={t('editor.blocks.common.size', 'Size')}
          value={widthPreset}
          onChange={(id) => {
            const preset = IMAGE_WIDTH_PRESETS.find((p) => p.id === id)
            if (preset) props.updateAttributes({ size: { width: preset.width } })
          }}
          options={[
            { value: 'small', label: 'S', title: t('editor.blocks.common.small', 'Small') },
            { value: 'medium', label: 'M', title: t('editor.blocks.common.medium', 'Medium') },
            { value: 'large', label: 'L', title: t('editor.blocks.common.large', 'Large') },
            { value: 'full', label: t('editor.blocks_v2.full', 'Full'), title: t('editor.blocks.common.full_width', 'Full width') },
          ]}
        />
        <p className="text-[11px] text-neutral-400">{t('editor.blocks_v2.drag_to_resize', 'Or drag the handle on the image’s edge.')}</p>
        <div className="flex flex-col gap-1.5">
          <span className="text-xs font-medium text-neutral-600">{t('editor.blocks_v2.image_frame.label', 'Frame')}</span>
          <div role="radiogroup" aria-label={t('editor.blocks_v2.image_frame.label', 'Frame')} className="grid grid-cols-5 gap-1.5">
            {IMAGE_FRAMES.map((f) => {
              const preview = imageFrameClasses(f)
              const active = view.frame === f
              const label = t(`editor.blocks_v2.image_frame.${f}`, { none: 'None', rounded: 'Rounded', shadow: 'Shadow', border: 'Border', polaroid: 'Polaroid' }[f])
              return (
                <button
                  key={f}
                  type="button"
                  role="radio"
                  aria-checked={active}
                  aria-label={label}
                  title={label}
                  onClick={() => props.updateAttributes({ frame: f === 'none' ? null : (f as ImageFrame) })}
                  className={`flex flex-col items-center gap-1 rounded-lg p-1 text-[10px] text-neutral-500 transition-colors outline-none focus-visible:ring-2 focus-visible:ring-sky-500/40 ${active ? 'bg-neutral-900/[0.06] text-neutral-900' : 'hover:bg-neutral-100'}`}
                >
                  <span className={`flex h-9 w-full items-center justify-center bg-neutral-50 ${preview.box}`} aria-hidden>
                    <span className={`block h-full w-full bg-gradient-to-br from-sky-200 to-violet-200 ${preview.img}`} />
                  </span>
                  <span className="max-w-full truncate">{label}</span>
                </button>
              )
            })}
          </div>
        </div>
      </BlockPopover>
      <BlockPopover
        open={altOpen}
        onOpenChange={setAltOpen}
        title={t('editor.blocks_v2.alt_text', 'Alt text')}
        trigger={
          <BlockToolbarButton label={t('editor.blocks_v2.alt_text', 'Alt text')} active={!!view.alt || view.decorative}>
            <TextT size={14} />
          </BlockToolbarButton>
        }
      >
        {!view.decorative && (
          <SettingsField
            label={t('editor.blocks_v2.alt_text_label', 'Describe the image')}
            hint={t('editor.blocks_v2.alt_text_hint', 'Read aloud by screen readers. Say what the image shows and why it is here.')}
          >
            <CommitInput
              multiline
              value={view.alt}
              onCommit={(v) => props.updateAttributes({ alt: v.trim().slice(0, 500) })}
              placeholder={t('editor.blocks_v2.alt_text_placeholder', 'A bar chart showing…')}
              aria-label={t('editor.blocks_v2.alt_text', 'Alt text')}
            />
          </SettingsField>
        )}
        {/* The description is kept, so unticking brings it back. */}
        <label className="flex items-start gap-2 text-xs text-neutral-600">
          <input
            type="checkbox"
            className="mt-0.5 h-4 w-4 shrink-0 accent-neutral-900"
            checked={view.decorative}
            onChange={(e) => props.updateAttributes({ decorative: e.target.checked || null })}
          />
          <span>
            <span className="block font-medium">{t('editor.blocks_v2.decorative', 'Decorative image')}</span>
            <span className="block text-[11px] leading-snug text-neutral-500">
              {t('editor.blocks_v2.decorative_hint', 'Screen readers skip it. Use this only when the image adds no information.')}
            </span>
          </span>
        </label>
      </BlockPopover>
      <BlockPopover
        open={linkOpen}
        onOpenChange={setLinkOpen}
        title={t('editor.blocks_v2.link', 'Link')}
        trigger={
          <BlockToolbarButton label={t('editor.blocks_v2.link', 'Link')} active={!!view.href}>
            <LinkSimple size={14} />
          </BlockToolbarButton>
        }
      >
        <SettingsField
          label={t('editor.blocks_v2.link_label', 'Open this link when clicked')}
          hint={t('editor.blocks_v2.link_hint', 'Opens in a new tab. Leave empty for no link.')}
        >
          <CommitInput
            value={attrs.href || ''}
            type="url"
            onCommit={(v) => {
              const href = v.trim() ? safeHref(normalizeUserUrl(v) || v) : null
              props.updateAttributes({ href })
              if (v.trim() && !href) toast.error(uploadErrorText(t, { code: 'url' }))
            }}
            placeholder="https://"
            aria-label={t('editor.blocks_v2.link', 'Link')}
          />
        </SettingsField>
        <label className="flex items-center justify-between gap-3 text-xs text-neutral-600">
          <span>{t('editor.blocks_v2.lightbox', 'Learners can expand the image')}</span>
          <input
            type="checkbox"
            className="h-4 w-4 accent-neutral-900"
            checked={view.lightbox}
            onChange={(e) => props.updateAttributes({ lightbox: e.target.checked })}
          />
        </label>
      </BlockPopover>
      <BlockToolbarDivider />
      <BlockToolbarButton label={t('editor.blocks_v2.replace', 'Replace')} onClick={() => pickFile(acceptFor('image'), (f) => upload.start(f))}>
        <ArrowsClockwise size={14} />
      </BlockToolbarButton>
      <BlockToolbarButton label={t('editor.blocks.image_block.expand_image')} onClick={() => setIsModalOpen(true)}>
        <ArrowsOut size={14} />
      </BlockToolbarButton>
      <BlockToolbarButton label={t('common.delete', 'Delete')} tone="danger" onClick={() => deleteBlock(props)}>
        <Trash size={14} />
      </BlockToolbarButton>
    </>
  )

  const frameWidth = view.width
  return (
    <>
      <NodeViewWrapper className="block-image w-full">
        <BlockChrome tone="media"
          selected={props.selected}
          forceToolbar={widthOpen || altOpen || linkOpen}
          label={<><ImageIcon size={11} weight="bold" />{t('editor.blocks.image')}</>}
          toolbar={toolbar}
          className="p-1"
        >
          <div className={`w-full flex flex-col ${ALIGN_CLASS[view.alignment]}`}>
            <Resizable
              key={String(frameWidth)}
              defaultSize={{ width: frameWidth, height: 'auto' }}
              handleStyles={{
                right: {
                  position: 'absolute',
                  width: 6,
                  height: 40,
                  top: 'calc(50% - 20px)',
                  right: -10,
                  borderRadius: 20,
                  cursor: 'col-resize',
                  backgroundColor: '#a3a3a3',
                },
              }}
              handleClasses={{ right: 'opacity-0 group-hover/block:opacity-100 transition-opacity' }}
              style={{ maxWidth: '100%', position: 'relative' }}
              maxWidth="100%"
              minWidth={120}
              enable={{ right: true }}
              onResizeStop={(_e, _direction, ref) => {
                const parentWidth = ref.parentElement?.clientWidth || 1000
                const width = Math.round(Math.min(ref.offsetWidth, parentWidth))
                props.updateAttributes({ size: { width: width >= parentWidth - 2 ? '100%' : width } })
              }}
            >
              <div className={frame.box ? `relative ${frame.box}` : 'relative'}>
                {imageUrl ? (
                  <img
                    src={imageUrl}
                    alt={view.alt}
                    className={view.frame === 'none' ? 'rounded-lg max-w-full h-auto' : `${frame.img} max-w-full h-auto`}
                    style={{ width: '100%' }}
                    draggable={false}
                  />
                ) : (
                  <div className="rounded-lg bg-neutral-100 aspect-video w-full animate-pulse" />
                )}
                {replacing && (
                  <div className="absolute inset-x-2 bottom-2">
                    <MediaSourcePicker
                      kind="image"
                      icon={<ImageIcon size={18} />}
                      title=""
                      onFile={() => {}}
                      task={replacing}
                      onCancel={upload.cancel}
                      onRetry={upload.retry}
                      onDismiss={upload.dismiss}
                    />
                  </div>
                )}
                {view.href && (
                  <span className="absolute bottom-2 start-2 inline-flex items-center gap-1 rounded-md bg-black/60 px-1.5 py-0.5 text-[10px] font-medium text-white">
                    <LinkSimple size={10} weight="bold" />
                    {linkHost(view.href)}
                  </span>
                )}
              </div>
            </Resizable>
            {unsplashCredit && <div style={{ width: frameWidth, maxWidth: '100%' }}>{unsplashCredit}</div>}
            {imageUrl && imageNeedsAlt(attrs) && (
              <button
                type="button"
                onClick={() => setAltOpen(true)}
                className="mt-1.5 inline-flex min-h-6 max-w-full items-center gap-1.5 rounded-md bg-amber-50 px-2 py-1 text-start text-[12px] font-medium text-amber-800 outline-none hover:bg-amber-100 focus-visible:ring-2 focus-visible:ring-sky-500/40"
              >
                <Warning size={13} weight="fill" className="shrink-0" />
                {t('editor.blocks_v2.alt_missing', 'No alt text yet. Describe this image or mark it as decorative.')}
              </button>
            )}
            <BlockCaption
              value={view.caption}
              editable
              selected={props.selected}
              onCommit={(caption) => props.updateAttributes({ caption })}
              style={{ width: frameWidth, maxWidth: '100%' }}
            />
            {upload.rejection && (
              <p role="alert" className="mt-1 text-xs text-rose-600">
                {uploadErrorText(t, { code: upload.rejection.code, kind: 'image', fileSize: upload.rejection.fileSize })}
              </p>
            )}
          </div>
        </BlockChrome>
      </NodeViewWrapper>
      {viewerModal}
    </>
  )
}

export default ImageBlockComponent
