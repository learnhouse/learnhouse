'use client'
import React, { useState, useCallback } from 'react'
import { CaretUp } from '@phosphor-icons/react'
import toast from 'react-hot-toast'
import { useTranslation } from 'react-i18next'
import { useLHSession } from '@components/Contexts/LHSessionContext'
import { useOrgMembership } from '@components/Contexts/OrgContext'
import { upvoteComment, removeCommentUpvote } from '@services/communities/discussions'
import { detailMessage } from '@services/utils/ts/requests'
import { cn } from '@/lib/utils'
import { useLHAnalytics, AnalyticsEvent } from '@services/analytics'
import { castVote, type VoteState } from './threadState'

interface CommentUpvoteButtonProps {
  commentUuid: string
  initialVoteCount: number
  initialHasVoted: boolean
  onVoteChange?: (_newCount: number, _hasVoted: boolean) => void
}

export function CommentUpvoteButton({
  commentUuid,
  initialVoteCount,
  initialHasVoted,
  onVoteChange,
}: CommentUpvoteButtonProps) {
  const { t } = useTranslation()
  const session = useLHSession() as any
  const { isUserPartOfTheOrg } = useOrgMembership()
  const { track } = useLHAnalytics('learner')
  const [voteCount, setVoteCount] = useState(initialVoteCount)
  const [hasVoted, setHasVoted] = useState(initialHasVoted)
  const [isLoading, setIsLoading] = useState(false)

  const isAuthenticated = session?.status === 'authenticated'
  const canVote = isAuthenticated && isUserPartOfTheOrg
  const accessToken = session?.data?.tokens?.access_token

  const handleVote = useCallback(async () => {
    if (!canVote || isLoading) return

    setIsLoading(true)

    const show = (vote: VoteState) => {
      setHasVoted(vote.hasVoted)
      setVoteCount(vote.count)
      onVoteChange?.(vote.count, vote.hasVoted)
    }
    try {
      const vote = await castVote({ count: voteCount, hasVoted }, show, (voted) =>
        voted ? upvoteComment(commentUuid, accessToken) : removeCommentUpvote(commentUuid, accessToken)
      )
      track(AnalyticsEvent.CommentUpvoted, {
        action: vote.hasVoted ? 'upvote' : 'remove',
        new_vote_count: vote.count,
      })
    } catch (err: any) {
      toast.error(detailMessage(err?.detail, t('communities.vote_failed')))
    } finally {
      setIsLoading(false)
    }
  }, [hasVoted, voteCount, canVote, isLoading, commentUuid, accessToken, onVoteChange, track, t])

  return (
    <button
      onClick={handleVote}
      disabled={!canVote || isLoading}
      className={cn(
        'flex flex-col items-center justify-center gap-0.5 min-w-10 px-2 py-1.5 rounded-xl ring-1 ring-inset transition-colors duration-150 text-xs',
        hasVoted
          ? 'bg-neutral-900 text-white ring-neutral-900'
          : 'bg-white text-neutral-500 ring-neutral-200 hover:ring-neutral-300 hover:text-neutral-900',
        !canVote && 'opacity-50 cursor-not-allowed',
        isLoading && 'opacity-70'
      )}
      title={canVote ? (hasVoted ? t('communities.remove_upvote') : t('communities.upvote_reply')) : t('communities.join_to_vote')}
    >
      <CaretUp
        size={14}
        weight="bold"
        className={cn(
          'transition-transform',
          hasVoted && 'text-white',
          isLoading && 'animate-pulse'
        )}
      />
      <span className="font-semibold tabular-nums">{voteCount}</span>
    </button>
  )
}

export default CommentUpvoteButton
