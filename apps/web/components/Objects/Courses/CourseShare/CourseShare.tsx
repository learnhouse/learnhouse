'use client'

import React, { useState, useRef, useEffect, useMemo } from 'react'
import { buttonClass } from '@components/Dashboard/Shared/DashKit/DashKit'
import { SiX, SiFacebook, SiWhatsapp, SiReddit } from '@icons-pack/react-simple-icons'
import { LinkSimple as Link2, Check, ShareNetwork as Share2 } from '@phosphor-icons/react'

const LinkedinIcon = ({ size = 24 }: { size?: number }) => (
  <svg role="img" viewBox="0 0 24 24" width={size} height={size} fill="currentColor" xmlns="http://www.w3.org/2000/svg">
    <path d="M20.447 20.452h-3.554v-5.569c0-1.328-.027-3.037-1.852-3.037-1.853 0-2.136 1.445-2.136 2.939v5.667H9.351V9h3.414v1.561h.046c.477-.9 1.637-1.85 3.37-1.85 3.601 0 4.267 2.37 4.267 5.455v6.286zM5.337 7.433a2.062 2.062 0 01-2.063-2.065 2.064 2.064 0 112.063 2.065zm1.782 13.019H3.555V9h3.564v11.452zM22.225 0H1.771C.792 0 0 .774 0 1.729v20.542C0 23.227.792 24 1.771 24h20.451C23.2 24 24 23.227 24 22.271V1.729C24 .774 23.2 0 22.222 0h.003z"/>
  </svg>
);
import { useTranslation } from 'react-i18next'
import { useLHAnalytics, AnalyticsEvent } from '@services/analytics'

interface CourseShareProps {
  courseUuid?: string
  courseName: string
  courseUrl: string
}

function CourseShare({ courseUuid, courseName, courseUrl }: CourseShareProps) {
  const { t } = useTranslation()
  const { track } = useLHAnalytics('learner')
  const [isOpen, setIsOpen] = useState(false)
  const [copied, setCopied] = useState(false)
  const dropdownRef = useRef<HTMLDivElement>(null)

  // courseUrl may be a relative path; getUriWithOrg returns a relative URL when
  // the user is already on the org's host (the common case on the course page).
  // Resolve it to an absolute URL so shared/copied links include the protocol
  // and base domain. No-op if an absolute URL was already passed. See issue #923.
  const absoluteCourseUrl = useMemo(() => {
    if (typeof window === 'undefined') return courseUrl
    try {
      return new URL(courseUrl, window.location.origin).toString()
    } catch {
      return courseUrl
    }
  }, [courseUrl])

  const shareText = t('courses.share_text', { name: courseName })
  const encodedUrl = encodeURIComponent(absoluteCourseUrl)
  const encodedText = encodeURIComponent(shareText)

  const shareLinks = [
    {
      name: 'LinkedIn',
      icon: LinkedinIcon,
      color: 'hover:bg-[#0A66C2] hover:text-white',
      url: `https://www.linkedin.com/sharing/share-offsite/?url=${encodedUrl}`,
    },
    {
      name: 'X',
      icon: SiX,
      color: 'hover:bg-black hover:text-white',
      url: `https://twitter.com/intent/tweet?url=${encodedUrl}&text=${encodedText}`,
    },
    {
      name: 'Facebook',
      icon: SiFacebook,
      color: 'hover:bg-[#1877F2] hover:text-white',
      url: `https://www.facebook.com/sharer/sharer.php?u=${encodedUrl}`,
    },
    {
      name: 'WhatsApp',
      icon: SiWhatsapp,
      color: 'hover:bg-[#25D366] hover:text-white',
      url: `https://wa.me/?text=${encodedText}%20${encodedUrl}`,
    },
    {
      name: 'Reddit',
      icon: SiReddit,
      color: 'hover:bg-[#FF4500] hover:text-white',
      url: `https://www.reddit.com/submit?url=${encodedUrl}&title=${encodedText}`,
    },
  ]

  const copyToClipboard = async () => {
    try {
      await navigator.clipboard.writeText(absoluteCourseUrl)
      track(AnalyticsEvent.CourseShared, {
        course_uuid: courseUuid,
        channel: 'copy_link',
        network: 'copy_link',
        source: 'course_page',
      })
      setCopied(true)
      setTimeout(() => setCopied(false), 2000)
    } catch (err) {
      console.error('Failed to copy:', err)
    }
  }

  // Close dropdown when clicking outside
  useEffect(() => {
    const handleClickOutside = (event: MouseEvent) => {
      if (dropdownRef.current && !dropdownRef.current.contains(event.target as Node)) {
        setIsOpen(false)
      }
    }

    document.addEventListener('mousedown', handleClickOutside)
    return () => document.removeEventListener('mousedown', handleClickOutside)
  }, [])

  // Close dropdown on Escape key
  useEffect(() => {
    if (!isOpen) return

    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setIsOpen(false)
      }
    }

    document.addEventListener('keydown', handleKeyDown)
    return () => document.removeEventListener('keydown', handleKeyDown)
  }, [isOpen])

  return (
    <div className="relative" ref={dropdownRef}>
      <button
        onClick={() => setIsOpen(!isOpen)}
        aria-expanded={isOpen}
        aria-haspopup="true"
        className={buttonClass('secondary', 'md')}
      >
        <Share2 size={14} />
        <span>{t('courses.share_course')}</span>
      </button>

      {isOpen && (
        <div className="absolute end-0 top-10 z-50 bg-white rounded-lg nice-shadow py-1 min-w-[160px]">
          {shareLinks.map((link) => {
            const Icon = link.icon
            return (
              <a
                key={link.name}
                href={link.url}
                target="_blank"
                rel="noopener noreferrer"
                onClick={() => {
                  track(AnalyticsEvent.CourseShared, {
                    course_uuid: courseUuid,
                    channel: link.name.toLowerCase(),
                    network: link.name,
                    source: 'course_page',
                  })
                  setIsOpen(false)
                }}
                className={`flex items-center gap-2.5 px-3 py-2 text-sm text-neutral-600 transition-all duration-200 ${link.color}`}
              >
                <Icon size={16} />
                <span>{link.name}</span>
              </a>
            )
          })}

          <button
            onClick={copyToClipboard}
            className={`flex items-center gap-2.5 w-full px-3 py-2 text-sm transition-all duration-200 ${
              copied
                ? 'bg-green-500 text-white'
                : 'text-neutral-600 hover:bg-neutral-100'
            }`}
          >
            {copied ? <Check size={16} /> : <Link2 size={16} />}
            <span>{copied ? t('courses.copied') : t('courses.copy_link')}</span>
          </button>
        </div>
      )}
    </div>
  )
}

export default CourseShare
