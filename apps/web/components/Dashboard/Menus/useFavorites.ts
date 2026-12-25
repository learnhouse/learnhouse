'use client'
import { useCallback, useMemo } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import toast from 'react-hot-toast'
import { useOrg } from '@components/Contexts/OrgContext'
import { useLHSession } from '@components/Contexts/LHSessionContext'
import { getAPIUrl } from '@services/config/config'
import { apiFetch, RequestBodyWithAuthHeader } from '@services/utils/ts/requests'
import { parseFavorites, sameFavorite, withFavorite, type Favorite } from '@/lib/dash/favorites'

const url = () => `${getAPIUrl()}users/me/preferences`

const readStored = async (token: string) => parseFavorites((await apiFetch(url(), token))?.favorites)

// Each save sends the whole list, so they go out one after the other.
let saving: Promise<unknown> = Promise.resolve()
let waiting = 0

/** The member's favorites in this organization. They are stored on the
 *  account; a change shows at once and is undone if it can't be saved. */
export function useFavorites() {
  const { t } = useTranslation()
  const org = useOrg() as any
  const session = useLHSession() as any
  const queryClient = useQueryClient()
  const orgId: number | undefined = org?.id
  const user = session?.data?.user
  const token: string | undefined = session?.data?.tokens?.access_token
  const queryKey = useMemo(() => ['users', 'me', 'favorites', user?.id], [user?.id])

  const { data: all = [] } = useQuery<Favorite[]>({
    queryKey,
    queryFn: () => readStored(token as string),
    enabled: !!user?.id && !!token,
    staleTime: 5 * 60_000,
  })
  const favorites = useMemo(() => all.filter((f) => f.org_id === orgId), [all, orgId])

  const isFavorite = useCallback(
    (kind: Favorite['kind'], ref: string) => !!orgId && all.some((f) => sameFavorite(f, { org_id: orgId, kind, ref })),
    [all, orgId],
  )

  const toggle = useCallback(
    (favorite: Omit<Favorite, 'org_id'>) => {
      if (!orgId || !token) return
      const entry: Favorite = { ...favorite, org_id: orgId }
      const shown = queryClient.getQueryData<Favorite[]>(queryKey) ?? []
      const starred = !shown.some((f) => sameFavorite(f, entry))
      queryClient.cancelQueries({ queryKey })
      queryClient.setQueryData(queryKey, withFavorite(shown, entry, starred))
      waiting += 1
      saving = saving.then(async () => {
        try {
          // Start from what is stored: another tab or device may have changed
          // the list since this one read it.
          const next = withFavorite(await readStored(token), entry, starred)
          const res = await fetch(url(), RequestBodyWithAuthHeader('PUT', { favorites: next }, null, token))
          if (!res.ok) throw new Error(String(res.status))
        } catch {
          toast.error(t('dashboard.nav.favorites_error'))
        } finally {
          waiting -= 1
          if (waiting === 0) queryClient.invalidateQueries({ queryKey })
        }
      })
    },
    [orgId, token, queryClient, queryKey, t],
  )

  return { favorites, isFavorite, toggle }
}
