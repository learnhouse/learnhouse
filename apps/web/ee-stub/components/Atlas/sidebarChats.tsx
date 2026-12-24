// OSS stub: Atlas (and its chats in the sidebar) requires Enterprise Edition.
import type React from 'react'

export interface SidebarChat {
  uuid: string
  title: string
  href: string
  active: boolean
  favorite: boolean
  running: boolean
  toggleFavorite: () => void
  onOpen: (_e: React.MouseEvent<HTMLElement>) => void
}

export interface SidebarChats {
  recent: SidebarChat[]
  favorites: SidebarChat[]
  current: SidebarChat | null
  isLoading: boolean
}

const NO_CHATS: SidebarChats = { recent: [], favorites: [], current: null, isLoading: false }

export function useAtlasSidebarChats(): SidebarChats {
  return NO_CHATS
}
