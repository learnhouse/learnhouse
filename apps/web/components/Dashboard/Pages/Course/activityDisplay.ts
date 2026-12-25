import type { ElementType } from 'react'
import { Backpack, Browsers, Cube, File, Globe, Lightning, MarkdownLogo, Package, PuzzlePiece, Radio, VideoCamera } from '@phosphor-icons/react'

type ActivityDisplay = { displayNameKey: string; Icon: ElementType; fallback?: string }

const ACTIVITIES: Record<string, ActivityDisplay> = {
  'TYPE_VIDEO': {
    displayNameKey: 'video',
    Icon: VideoCamera
  },
  'TYPE_DOCUMENT': {
    displayNameKey: 'document',
    Icon: File
  },
  'TYPE_ASSIGNMENT': {
    displayNameKey: 'assignment',
    Icon: Backpack
  },
  'TYPE_DYNAMIC': {
    displayNameKey: 'dynamic',
    Icon: Browsers
  },
  'TYPE_SCORM': {
    displayNameKey: 'scorm',
    Icon: Package
  },
  'TYPE_LIVE_SESSION': {
    displayNameKey: 'livesession',
    Icon: Radio
  },
  'TYPE_PLAY': {
    displayNameKey: 'play',
    Icon: Lightning,
    fallback: 'Play'
  },
  'TYPE_CUSTOM': {
    displayNameKey: 'custom',
    Icon: PuzzlePiece
  }
}

const UNKNOWN_ACTIVITY: ActivityDisplay = { displayNameKey: 'dynamic', Icon: Browsers }

// The icon and name of an activity's type.
export function activityDisplay(activityType: string, activitySubType?: string): ActivityDisplay {
  if (activitySubType === 'SUBTYPE_DYNAMIC_MARKDOWN') return { displayNameKey: 'markdown', Icon: MarkdownLogo }
  if (activitySubType === 'SUBTYPE_DYNAMIC_EMBED') return { displayNameKey: 'embed', Icon: Globe }
  if (activitySubType === 'SUBTYPE_DYNAMIC_RESOURCE') return { displayNameKey: 'resource', Icon: Cube }
  return ACTIVITIES[activityType] ?? UNKNOWN_ACTIVITY
}
