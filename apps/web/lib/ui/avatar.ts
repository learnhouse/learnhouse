import { getUserAvatarMediaDirectory } from '@services/media/media'

export function avatarUrl(user: { avatar_image: string; user_uuid: string } | null | undefined): string {
  if (!user?.avatar_image) return ''
  if (/^https?:\/\//.test(user.avatar_image)) return user.avatar_image
  return getUserAvatarMediaDirectory(user.user_uuid, user.avatar_image)
}

export function initials(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean)
  if (!parts.length) return '?'
  return ((parts[0][0] || '') + (parts.length > 1 ? parts[parts.length - 1][0] : '')).toUpperCase()
}

/** Stable pastel per seed, for avatar fallbacks. */
export function seedColor(seed: string | number): string {
  const s = String(seed)
  let h = 0
  for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) % 360
  return `hsl(${h} 55% 88%)`
}

export function seedInk(seed: string | number): string {
  const s = String(seed)
  let h = 0
  for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) % 360
  return `hsl(${h} 45% 30%)`
}
