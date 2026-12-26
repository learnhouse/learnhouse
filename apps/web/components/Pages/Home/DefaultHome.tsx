'use client'
import React from 'react'
import Link from 'next/link'
import { useTranslation } from 'react-i18next'
import { ArrowRight, BookOpen } from '@phosphor-icons/react'
import { useOrg } from '@components/Contexts/OrgContext'
import { useLHSession } from '@components/Contexts/LHSessionContext'
import OrgSquareLogo, { hasOrgLogo } from '@components/Objects/Org/OrgSquareLogo'
import CourseThumbnail from '@components/Objects/Thumbnails/CourseThumbnail'
import GeneralWrapperStyled from '@components/Objects/StyledElements/Wrappers/GeneralWrapper'
import { getUriWithOrg } from '@services/config/config'
import { useCourses } from '@/hooks/queries/useCourses'
import { useContentLanguage } from '@/hooks/useContentLanguage'
import { withNextParam } from '@/lib/auth/nextParam'

/** Courses on the home page; the catalog has the rest. */
const HOME_COURSES = 8

/** The home page of an organization without a page of its own: who it is, and its courses. */
export default function DefaultHome({ orgslug }: { orgslug: string }) {
  const { t } = useTranslation()
  const org = useOrg() as any
  const session = useLHSession() as any
  const contentLang = useContentLanguage()
  const { data, isLoading } = useCourses(orgslug, { lang: contentLang.lang || undefined, enabled: contentLang.ready })
  const courses: any[] = Array.isArray(data) ? data : []
  const loading = isLoading || (!contentLang.ready && !data)

  return (
    <GeneralWrapperStyled>
      <header className="mb-8 flex flex-col items-center gap-3 pt-6 text-center sm:pt-10">
        {hasOrgLogo(org) && (
          <div className="h-16 w-16 overflow-hidden rounded-2xl bg-white nice-shadow">
            <OrgSquareLogo org={org} fallback={null} />
          </div>
        )}
        <h1 className="lh-t-heading text-2xl font-bold tracking-tight text-neutral-900 sm:text-3xl" dir="auto">
          {org?.name}
        </h1>
        {org?.description && (
          <p className="max-w-2xl text-sm text-neutral-500 sm:text-base" dir="auto">
            {org.description}
          </p>
        )}
      </header>

      <section aria-labelledby="home-courses">
        <div className="mb-4 flex items-center justify-between gap-3">
          <h2 id="home-courses" className="text-lg font-bold text-neutral-900">
            {t('courses.courses')}
          </h2>
          {courses.length > HOME_COURSES && (
            <Link
              href={getUriWithOrg(orgslug, '/courses')}
              className="inline-flex items-center gap-1.5 text-sm font-medium text-neutral-500 hover:text-neutral-900"
            >
              {t('common.view_all')}
              <ArrowRight size={14} className="rtl:rotate-180" />
            </Link>
          )}
        </div>
        {!loading && courses.length === 0 ? (
          <div className="flex flex-col items-center gap-3 rounded-2xl border-2 border-dashed border-neutral-100 px-4 py-12 text-center">
            <BookOpen size={32} weight="duotone" className="text-neutral-300" />
            {/* A visitor gets an empty list when no course is public. */}
            <p className="text-sm text-neutral-500">
              {session?.status === 'authenticated' ? t('courses.no_courses') : t('courses.sign_in_to_see_courses')}
            </p>
            {session?.status === 'unauthenticated' && (
              <Link
                href={getUriWithOrg(orgslug, withNextParam('/login', '/'))}
                className="lh-t-btn inline-flex items-center rounded-lg bg-neutral-900 px-4 py-2 text-sm font-semibold text-white hover:bg-neutral-800"
              >
                {t('auth.sign_in')}
              </Link>
            )}
          </div>
        ) : (
          <div className="lh-t-grid grid grid-cols-1 gap-4 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-4">
            {loading
              ? [0, 1, 2, 3].map((i) => <div key={i} className="aspect-[4/3] animate-pulse rounded-xl bg-neutral-100" />)
              : courses
                  .slice(0, HOME_COURSES)
                  .map((course, i) => <CourseThumbnail key={course.course_uuid} course={course} orgslug={orgslug} isPriority={i < 3} />)}
          </div>
        )}
      </section>
    </GeneralWrapperStyled>
  )
}
