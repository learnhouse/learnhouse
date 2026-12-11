'use client'

import React, { Suspense, useMemo, useState } from 'react'
import Link from 'next/link'
import { useSearchParams } from 'next/navigation'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { ArrowRight, CheckCircle, CircleNotch, Plus, WarningCircle } from '@phosphor-icons/react'
import { useLHSession } from '@components/Contexts/LHSessionContext'
import { canManageOrgFromSession } from '@components/Hooks/useAdminStatus'
import OrgSquareLogo from '@components/Objects/Org/OrgSquareLogo'
import { getAPIUrl, getUriWithOrg } from '@services/config/config'
import { apiFetch } from '@services/utils/ts/requests'
import { createOrgWithOnboarding } from '@services/onboarding/onboarding'
import { attemptKey, rememberCreated, sessionStore } from '@services/onboarding/createAttempt'
import { Button, INPUT } from '@/design'
import { planNameById } from '@/app/(hub)/_billing/planText'

// Where AWS Marketplace buyers land after subscribing (the fulfillment route
// sets an httpOnly cookie, then redirects here). They sign in, pick or create
// the organization, and the plan AWS bills for is applied to it. Nothing here
// takes a payment: AWS already did.

const NEXT = encodeURIComponent('/aws-marketplace')
const SUPPORT_EMAIL = 'hello@learnhouse.app'

type Registration = {
  status: 'pending' | 'active' | 'ended'
  org_id: number | null
  plan: string | null
  dimension: string | null
  expires_at: string | null
  account_hint: string | null
}

type OrgLite = { id: number; slug: string; name: string; logo_image?: string | null }

async function fetchRegistration(): Promise<Registration | null> {
  const res = await fetch('/api/billing/aws-marketplace/registration', { credentials: 'include', cache: 'no-store' })
  if (res.status === 404) return null
  if (!res.ok) throw new Error(`registration ${res.status}`)
  return res.json()
}

async function linkOrg(orgId: number): Promise<{ ok: true; plan: string | null } | { ok: false; error: string }> {
  const res = await fetch('/api/billing/aws-marketplace/link', {
    method: 'POST',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ orgId }),
  })
  const body = await res.json().catch(() => ({}))
  if (res.ok) return { ok: true, plan: typeof body?.plan === 'string' ? body.plan : null }
  return { ok: false, error: typeof body?.error === 'string' ? body.error : '' }
}

function Shell({ children }: { children: React.ReactNode }) {
  return (
    <div className="fixed inset-0 z-[100] bg-white overflow-y-auto">
      <div className="min-h-screen flex items-start sm:items-center justify-center px-4 py-12">
        <div className="w-full max-w-lg">
          <div className="flex items-center gap-2 mb-6 text-xs font-medium text-neutral-500">
            <span className="px-2 py-0.5 rounded-full bg-amber-50 text-amber-800 ring-1 ring-inset ring-amber-200">
              AWS Marketplace
            </span>
          </div>
          {children}
        </div>
      </div>
    </div>
  )
}

function Notice({ tone, children }: { tone: 'error' | 'info'; children: React.ReactNode }) {
  const cls = tone === 'error' ? 'bg-rose-50 text-rose-800 ring-rose-200' : 'bg-neutral-50 text-neutral-700 ring-neutral-200'
  return (
    <div className={`flex gap-2 items-start rounded-xl px-3 py-2.5 text-sm ring-1 ring-inset ${cls}`}>
      <WarningCircle size={16} weight="fill" className="mt-0.5 shrink-0" />
      <div>{children}</div>
    </div>
  )
}

function AwsMarketplaceSetup() {
  const { t } = useTranslation()
  const session = useLHSession() as any
  const searchParams = useSearchParams()
  const queryClient = useQueryClient()
  const token = session?.data?.tokens?.access_token
  const isAuthenticated = session?.status === 'authenticated'
  const sessionLoading = session?.status === 'loading'
  const landingError = searchParams?.get('error')

  const [busyOrg, setBusyOrg] = useState<number | 'new' | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [linked, setLinked] = useState<OrgLite | null>(null)
  const [linkedPlan, setLinkedPlan] = useState<string | null>(null)
  const [newName, setNewName] = useState('')

  const registration = useQuery({
    queryKey: ['billing', 'aws-marketplace', 'registration'],
    queryFn: fetchRegistration,
    enabled: isAuthenticated,
    retry: 1,
  })

  const orgsQuery = useQuery({
    queryKey: ['orgs', 'user'],
    queryFn: () => apiFetch(`${getAPIUrl()}orgs/user/page/1/limit/50`, token),
    enabled: isAuthenticated && !!token,
    staleTime: 60_000,
  })

  const manageable: OrgLite[] = useMemo(
    () => (Array.isArray(orgsQuery.data) ? orgsQuery.data.filter((o: any) => canManageOrgFromSession(session, o.id)) : []),
    [orgsQuery.data, session],
  )

  const planName = (plan: string | null | undefined) =>
    plan ? planNameById(t, plan, plan.charAt(0).toUpperCase() + plan.slice(1)) : ''

  const attach = async (org: OrgLite) => {
    setBusyOrg(org.id)
    setError(null)
    const res = await linkOrg(org.id)
    setBusyOrg(null)
    if (res.ok) {
      // The link drops the registration cookie, so keep what it returned.
      setLinked(org)
      setLinkedPlan(res.plan)
      queryClient.invalidateQueries({ queryKey: ['orgs', 'user'] })
    } else {
      setError(res.error || t('billing.aws_marketplace.link_failed', { defaultValue: 'We could not attach the subscription. Try again in a minute.' }))
    }
  }

  const createAndAttach = async (e: React.FormEvent) => {
    e.preventDefault()
    const name = newName.trim()
    if (!name || busyOrg) return
    setBusyOrg('new')
    setError(null)
    try {
      const res = await createOrgWithOnboarding(token, { name }, attemptKey(sessionStore(), name))
      const org = res.org as OrgLite
      rememberCreated(sessionStore(), { id: org.id, slug: org.slug, name: org.name ?? name })
      try {
        await session?.update?.(true)
      } catch {
        /* the link call checks the role server-side anyway */
      }
      setBusyOrg(null)
      await attach(org)
    } catch (err: any) {
      setBusyOrg(null)
      const detail = err?.detail
      setError(
        (typeof detail === 'string' && detail) ||
          (typeof detail?.message === 'string' && detail.message) ||
          t('billing.aws_marketplace.create_failed', { defaultValue: 'We could not create the organization. Try another name.' }),
      )
    }
  }

  // ── Not signed in ──
  if (sessionLoading) {
    return (
      <Shell>
        <CircleNotch size={20} className="animate-spin text-neutral-400" />
      </Shell>
    )
  }

  if (!isAuthenticated) {
    return (
      <Shell>
        <h1 className="text-2xl font-semibold tracking-tight text-neutral-900">
          {t('billing.aws_marketplace.title', { defaultValue: 'Finish setting up LearnHouse' })}
        </h1>
        <p className="mt-2 text-sm text-neutral-600">
          {t('billing.aws_marketplace.signin_body', {
            defaultValue: 'Your AWS subscription is ready. Sign in or create a LearnHouse account, then choose the organization it pays for.',
          })}
        </p>
        {landingError && (
          <div className="mt-4">
            <LandingError code={landingError} />
          </div>
        )}
        <div className="mt-6 flex flex-wrap gap-2">
          <Link href={`/login?next=${NEXT}`}>
            <Button variant="primary" icon={<ArrowRight size={14} />}>
              {t('billing.aws_marketplace.sign_in', { defaultValue: 'Sign in' })}
            </Button>
          </Link>
          <Link href={`/signup?next=${NEXT}`}>
            <Button variant="secondary">{t('billing.aws_marketplace.create_account', { defaultValue: 'Create an account' })}</Button>
          </Link>
        </div>
      </Shell>
    )
  }

  // ── Done ──
  const done = linked ?? (registration.data?.status === 'active' && registration.data.org_id
    ? manageable.find((o) => o.id === registration.data?.org_id) ?? null
    : null)
  if (done) {
    return (
      <Shell>
        <CheckCircle size={32} weight="fill" className="text-emerald-600" />
        <h1 className="mt-3 text-2xl font-semibold tracking-tight text-neutral-900">
          {t('billing.aws_marketplace.done_title', { defaultValue: 'You are all set' })}
        </h1>
        <p className="mt-2 text-sm text-neutral-600">
          {t('billing.aws_marketplace.done_body', {
            defaultValue: '{{org}} is on the {{plan}} plan, billed through AWS Marketplace.',
            org: done.name,
            plan: planName(linkedPlan ?? registration.data?.plan) || t('billing.aws_marketplace.your_plan', { defaultValue: 'paid' }),
          })}
        </p>
        <div className="mt-6">
          <a href={getUriWithOrg(done.slug, '/dash')}>
            <Button variant="primary" icon={<ArrowRight size={14} />}>
              {t('billing.aws_marketplace.open_org', { defaultValue: 'Open {{org}}', org: done.name })}
            </Button>
          </a>
        </div>
      </Shell>
    )
  }

  if (registration.isLoading || orgsQuery.isLoading) {
    return (
      <Shell>
        <CircleNotch size={20} className="animate-spin text-neutral-400" />
      </Shell>
    )
  }

  // ── No subscription in this browser ──
  if (!registration.data) {
    return (
      <Shell>
        <h1 className="text-2xl font-semibold tracking-tight text-neutral-900">
          {t('billing.aws_marketplace.none_title', { defaultValue: 'No AWS subscription to set up' })}
        </h1>
        <div className="mt-4 space-y-3">
          {landingError && <LandingError code={landingError} />}
          {registration.isError && (
            <Notice tone="error">
              {t('billing.aws_marketplace.unavailable', { defaultValue: 'AWS Marketplace is unavailable right now. Try again in a minute.' })}
            </Notice>
          )}
          <p className="text-sm text-neutral-600">
            {t('billing.aws_marketplace.none_body', {
              defaultValue:
                'Open LearnHouse from your AWS Marketplace subscriptions page ("Set up your account") and you will land back here. The link works for 24 hours.',
            })}
          </p>
          <p className="text-sm text-neutral-600">
            {t('billing.aws_marketplace.help', { defaultValue: 'Need help? Write to {{email}}.', email: SUPPORT_EMAIL })}
          </p>
        </div>
      </Shell>
    )
  }

  const reg = registration.data
  const plan = planName(reg.plan)

  // ── Pick the organization ──
  return (
    <Shell>
      <h1 className="text-2xl font-semibold tracking-tight text-neutral-900">
        {t('billing.aws_marketplace.pick_title', { defaultValue: 'Choose the organization' })}
      </h1>
      <p className="mt-2 text-sm text-neutral-600">
        {plan
          ? t('billing.aws_marketplace.pick_body_plan', {
              defaultValue: 'Your AWS subscription (account ending {{hint}}) pays for the {{plan}} plan. Pick the organization it applies to.',
              hint: reg.account_hint ?? '????',
              plan,
            })
          : t('billing.aws_marketplace.pick_body_pending', {
              defaultValue: 'AWS is still confirming your subscription (account ending {{hint}}). This usually takes a minute: wait a moment, then pick the organization.',
              hint: reg.account_hint ?? '????',
            })}
      </p>

      {error && (
        <div className="mt-4">
          <Notice tone="error">{error}</Notice>
        </div>
      )}

      {manageable.length > 0 && (
        <ul className="mt-6 divide-y divide-neutral-100 rounded-2xl ring-1 ring-inset ring-neutral-200 overflow-hidden">
          {manageable.map((org) => (
            <li key={org.id} className="flex items-center gap-3 px-4 py-3">
              <div className="w-8 h-8 rounded-lg overflow-hidden ring-1 ring-inset ring-black/5 shrink-0">
                <OrgSquareLogo
                  org={org}
                  fallback={
                    <div className="w-full h-full bg-neutral-100 flex items-center justify-center text-neutral-700 font-semibold text-sm">
                      {(org.name || org.slug || '?').trim().charAt(0).toUpperCase()}
                    </div>
                  }
                />
              </div>
              <div className="min-w-0 flex-1">
                <div className="text-sm font-medium text-neutral-900 truncate">{org.name}</div>
                <div className="text-xs text-neutral-500 truncate">{org.slug}</div>
              </div>
              <Button
                variant="secondary"
                size="sm"
                loading={busyOrg === org.id}
                disabled={busyOrg !== null}
                onClick={() => attach(org)}
              >
                {t('billing.aws_marketplace.use_org', { defaultValue: 'Use this one' })}
              </Button>
            </li>
          ))}
        </ul>
      )}

      <form onSubmit={createAndAttach} className="mt-6">
        <label htmlFor="aws-new-org" className="block text-xs font-medium text-neutral-500 mb-1.5">
          {manageable.length > 0
            ? t('billing.aws_marketplace.or_create', { defaultValue: 'Or create a new organization' })
            : t('billing.aws_marketplace.create', { defaultValue: 'Name your organization' })}
        </label>
        <div className="flex gap-2">
          <input
            id="aws-new-org"
            className={INPUT}
            value={newName}
            maxLength={80}
            onChange={(e) => setNewName(e.target.value)}
            placeholder={t('billing.aws_marketplace.name_placeholder', { defaultValue: 'Acme Academy' })}
          />
          <Button
            type="submit"
            variant="primary"
            icon={<Plus size={14} />}
            loading={busyOrg === 'new'}
            disabled={!newName.trim() || busyOrg !== null}
          >
            {t('billing.aws_marketplace.create_button', { defaultValue: 'Create' })}
          </Button>
        </div>
      </form>

      <p className="mt-8 text-xs text-neutral-500">
        {t('billing.aws_marketplace.help', { defaultValue: 'Need help? Write to {{email}}.', email: SUPPORT_EMAIL })}
      </p>
    </Shell>
  )
}

function LandingError({ code }: { code: string }) {
  const { t } = useTranslation()
  const text =
    code === 'invalid_token'
      ? t('billing.aws_marketplace.err_invalid', {
          defaultValue: 'That AWS link has expired. Open LearnHouse again from your AWS Marketplace subscriptions page.',
        })
      : code === 'missing_token'
        ? t('billing.aws_marketplace.err_missing', { defaultValue: 'This page needs a link from AWS Marketplace.' })
        : t('billing.aws_marketplace.unavailable', { defaultValue: 'AWS Marketplace is unavailable right now. Try again in a minute.' })
  return <Notice tone="error">{text}</Notice>
}

export default function AwsMarketplacePage() {
  return (
    <Suspense fallback={null}>
      <AwsMarketplaceSetup />
    </Suspense>
  )
}
