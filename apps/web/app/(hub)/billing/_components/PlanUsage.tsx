'use client'
import React, { useState } from 'react'
import { Cube, ArrowSquareOut, X, Plus, BookOpen, Users, UserCheck, ShieldCheck, Lightning, HourglassMedium } from '@phosphor-icons/react'
import { AIMark } from '@components/Objects/AI/AIBrand'
import toast from 'react-hot-toast'
import { useTranslation } from 'react-i18next'
import { planName, planNameById, planNameByLabel, featureLabel, featureBadge, packLabel } from '../../_billing/planText'
import {
  Dialog,
  DialogContent,
  DialogTitle,
} from '@components/ui/dialog'
import {
  findPlan,
  applyPlanLimits,
  getCurrencySymbol,
  calcPrice,
  PACK_CATALOG,
  PURCHASABLE_PACKS,
  getPackPrice,
  getPackCurrencySymbol,
  type PackCatalogEntry,
  type PriceOverrides,
  type PackPrices,
  type PlanLimits,
} from '../_lib/plans'
import {
  billingPortal,
  billingCancel,
  billingPackCheckout,
  type SubscriptionDetail,
  type UpcomingInvoice,
  type PastInvoice,
} from '../_lib/billingClient'
import type { OrgUsageResponse, ActiveUsersSummary } from '@services/orgs/usage'
import UsageBar from './UsageBar'
import BillingSummary from './BillingSummary'
import InvoiceHistory from './InvoiceHistory'
import DowngradePreview from '@components/Billing/DowngradePreview'
import type { DowngradePreview as DowngradePreviewData } from '@services/orgs/planOverview'
import { trialProgress, type OrgTrial } from '@services/plans/trial'

interface PlanUsageProps {
  org: any
  currentPlanId: string
  isOrgActive: boolean
  subscription: SubscriptionDetail | null
  subLoading: boolean
  usage?: OrgUsageResponse
  usageError?: boolean
  /** `GET /orgs/{id}/active-users`. Carries members_beyond_included, which the
   *  usage payload omits. */
  activeUsers?: ActiveUsersSummary
  upcomingInvoice?: UpcomingInvoice | null
  invoices?: PastInvoice[]
  aiCredits: any
  packsData: any
  priceOverrides?: PriceOverrides
  packPrices?: PackPrices
  planLimits?: PlanLimits
  /** The free trial, when one is running (SaaS). */
  trial?: OrgTrial | null
  /** What a move to Free would change (shown before cancelling). */
  downgradePreview?: DowngradePreviewData | null
  /** Open the plan-switch wizard. */
  onSwitch: () => void
  /** Re-fetch subscription/usage after a change. */
  onChanged: () => void
}

export default function PlanUsage({
  org,
  currentPlanId,
  isOrgActive,
  subscription,
  subLoading,
  usage,
  usageError,
  activeUsers,
  upcomingInvoice,
  invoices,
  aiCredits,
  packsData,
  priceOverrides,
  packPrices,
  planLimits,
  trial,
  downgradePreview,
  onSwitch,
  onChanged,
}: PlanUsageProps) {
  const { t } = useTranslation()
  const rawPlan = findPlan(currentPlanId)
  const plan = rawPlan ? applyPlanLimits(rawPlan, planLimits) : undefined

  const [cancelLoading, setCancelLoading] = useState(false)
  const [confirmCancel, setConfirmCancel] = useState(false)
  const [packLoading, setPackLoading] = useState<string | null>(null)
  const [disclaimerPack, setDisclaimerPack] = useState<PackCatalogEntry | null>(null)

  const features = usage?.features
  const activePacks: any[] = packsData?.active_packs ?? []

  // Free is the only plan where a limit actually blocks anything. Paid plans
  // allow overage and bill it (see check_limits_with_usage in the API), so
  // showing them a red "limit reached" bar would be a lie.
  const isFreePlan = currentPlanId === 'free'
  const activeMembers = features?.active_members
  const overageUnits = activeMembers?.overage_units ?? 0
  const overageUsd = activeMembers?.overage_usd ?? 0

  // Active-member billing only exists on SaaS paid plans: a free org cannot
  // exceed its member cap, so it can never accrue an active-member charge.
  const showActiveMembers =
    !isFreePlan && usage?.mode === 'saas' && !!activeMembers

  // The seats the plan itself includes, distinct from `members.limit`, which
  // resolve_feature() may have raised via an override.
  const includedMembers = features?.members?.plan_limit ?? activeUsers?.plan_limit
  const includedMembersLabel =
    includedMembers === undefined || includedMembers === 'unlimited' || includedMembers === 0
      ? t('billing.unlimited_lower', { defaultValue: 'unlimited' })
      : includedMembers.toLocaleString()

  // Prefer the active-users endpoint: it ranks members by join date to work out
  // who is actually beyond the included seats. Fall back to a plain subtraction
  // when that request hasn't landed.
  const membersBeyondPlan =
    activeUsers?.members_beyond_included ??
    (typeof includedMembers === 'number' && includedMembers > 0
      ? Math.max(0, (features?.members?.usage ?? 0) - includedMembers)
      : 0)

  const price = (() => {
    if (!plan || plan.monthlyPrice === 0) return 0
    const billing = subscription?.billing ?? 'monthly'
    return calcPrice(plan.monthlyPrice, billing, currentPlanId, priceOverrides)
  })()

  const periodEnd = subscription?.currentPeriodEnd
    ? new Date(subscription.currentPeriodEnd * 1000).toLocaleDateString('en-US', {
        year: 'numeric',
        month: 'short',
        day: 'numeric',
      })
    : null

  async function handleManageBilling() {
    try {
      const { url } = await billingPortal()
      if (!url) {
        toast.error(t('billing.no_billing_account', { defaultValue: 'No billing account found. Subscribe to a plan first.' }))
        return
      }
      window.open(url, '_blank')
    } catch {
      toast.error(t('billing.portal_error', { defaultValue: 'Could not open billing portal. Please try again.' }))
    }
  }

  async function handleCancelSubscription() {
    if (!org?.id) return
    setCancelLoading(true)
    try {
      setConfirmCancel(false)
      await billingCancel({ orgId: org.id })
      toast.success(t('billing.cancel_success', { defaultValue: 'Subscription will be canceled at the end of the billing period.' }))
      onChanged()
    } catch (err: any) {
      toast.error(err?.message ?? t('billing.cancel_error', { defaultValue: 'Failed to cancel subscription. Please try again.' }))
    } finally {
      setCancelLoading(false)
    }
  }

  async function handleConfirmPurchase() {
    if (!disclaimerPack || !org?.id) return
    const packId = disclaimerPack.id
    setPackLoading(packId)
    setDisclaimerPack(null)
    try {
      const { url } = await billingPackCheckout({ packId, orgId: org.id, orgSlug: org.slug })
      window.location.href = url
    } catch (err: any) {
      toast.error(err?.message ?? t('billing.checkout_error', { defaultValue: 'Failed to start checkout.' }))
    } finally {
      setPackLoading(null)
    }
  }

  return (
    <div className="pt-2 space-y-5">
      {/* Header */}
      <div className="flex items-start justify-between gap-4">
        <div>
          <h1 className="font-bold text-2xl tracking-tight text-black">
            {t('billing.plan_and_usage', { defaultValue: 'Plan & Usage' })}
          </h1>
          <p className="mt-1 text-sm text-black/40">
            {t('billing.plan_and_usage_subtitle', { defaultValue: 'Manage your subscription and monitor resource usage.' })}
          </p>
        </div>
        {subscription && (
          <button
            onClick={handleManageBilling}
            className="flex items-center gap-2 px-4 py-2 bg-white border border-black/[0.08] text-black/60 rounded-xl text-[13px] font-semibold hover:bg-black/[0.03] transition-colors flex-shrink-0"
          >
            <ArrowSquareOut size={13} />
            {t('billing.billing', { defaultValue: 'Billing' })}
          </button>
        )}
      </div>

      {/* Alerts */}
      {isOrgActive === false && (
        <div className="bg-red-50 border border-red-200 rounded-xl px-5 py-3.5 flex items-center justify-between">
          <p className="text-[13px] font-medium text-red-700">
            {t('billing.org_inactive', { defaultValue: 'Your organization is inactive. Upgrade your plan to restore access.' })}
          </p>
          <button
            onClick={onSwitch}
            className="text-[13px] font-bold px-3.5 py-1.5 bg-red-600 text-white rounded-lg hover:bg-red-700 transition-colors flex-shrink-0 ms-4"
          >
            {t('billing.upgrade', { defaultValue: 'Upgrade' })}
          </button>
        </div>
      )}
      {subscription?.cancelAtPeriodEnd && (
        <div className="bg-amber-50 border border-amber-200 rounded-xl px-5 py-3.5">
          <p className="text-[13px] font-medium text-amber-700">
            {t('billing.cancels_on', { defaultValue: `Your subscription will cancel on ${periodEnd}. Access continues until then.`, periodEnd })}
          </p>
        </div>
      )}

      {/* Free trial: days left, one action */}
      {trial && !subscription && (
        <div className="bg-white rounded-2xl nice-shadow overflow-hidden" data-testid="billing-trial">
          <div className="px-6 py-6 flex items-center justify-between gap-6 flex-wrap">
            <div className="flex items-center gap-4 min-w-0">
              <div className="w-11 h-11 rounded-xl bg-violet-50 text-violet-600 flex items-center justify-center shrink-0">
                <HourglassMedium size={20} weight="duotone" />
              </div>
              <div className="min-w-0">
                <p className="text-[15px] font-bold text-black">
                  {t('billing.trial.title', { plan: planNameById(t, trial.plan, trial.plan), count: trial.days_left })}
                </p>
                <p className="text-[13px] text-black/40 mt-0.5">{t('billing.trial.desc')}</p>
                <div className="mt-2.5 h-1 w-48 max-w-full overflow-hidden rounded-full bg-black/[0.06]">
                  <div className="h-full rounded-full bg-violet-500/80" style={{ width: `${trialProgress(trial)}%` }} />
                </div>
              </div>
            </div>
            <button
              onClick={onSwitch}
              className="flex items-center gap-2 px-5 py-2.5 bg-black text-white rounded-xl text-[13px] font-semibold hover:bg-black/80 transition-colors flex-shrink-0"
            >
              <Cube size={14} />
              {t('billing.trial.choose')}
            </button>
          </div>
          {downgradePreview && (
            <details className="border-t border-black/[0.05] px-6 py-4 group">
              <summary className="cursor-pointer text-[13px] font-semibold text-black/60 hover:text-black">
                {t('billing.trial.what_happens')}
              </summary>
              <DowngradePreview preview={downgradePreview} className="mt-3" />
            </details>
          )}
        </div>
      )}

      {/* Free plan upgrade prompt */}
      {!trial && !subscription && !subLoading && currentPlanId === 'free' && (
        <div className="bg-white rounded-2xl nice-shadow overflow-hidden">
          <div className="px-6 py-6 flex items-center justify-between gap-6 flex-wrap">
            <div className="flex items-center gap-4">
              {plan && (
                <span className={`inline-flex px-2.5 py-1 text-xs font-semibold rounded-md border ${plan.badge}`}>
                  {planName(t, plan)}
                </span>
              )}
              <div>
                <p className="text-[15px] font-bold text-black">
                  {t('billing.on_free_plan', { defaultValue: "You're on the free plan" })}
                </p>
                <p className="text-[13px] text-black/40 mt-0.5">
                  {t('billing.free_upsell', { defaultValue: 'Upgrade to unlock AI features, custom domains, and more.' })}
                </p>
              </div>
            </div>
            <button
              onClick={onSwitch}
              className="flex items-center gap-2 px-5 py-2.5 bg-black text-white rounded-xl text-[13px] font-semibold hover:bg-black/80 transition-colors flex-shrink-0"
            >
              <Cube size={14} />
              {t('billing.upgrade', { defaultValue: 'Upgrade' })}
            </button>
          </div>
        </div>
      )}

      {/* Non-Stripe managed plan (e.g. enterprise) */}
      {!trial && !subscription && !subLoading && currentPlanId !== 'free' && (
        <div className="bg-white rounded-2xl nice-shadow overflow-hidden">
          <div className="px-6 py-6 flex items-center justify-between gap-6 flex-wrap">
            <div className="flex items-center gap-4">
              {plan && (
                <span className={`inline-flex px-2.5 py-1 text-xs font-semibold rounded-md border ${plan.badge}`}>
                  {planName(t, plan)}
                </span>
              )}
              <div>
                <p className="text-[15px] font-bold text-black">
                  {t('billing.on_named_plan', { defaultValue: `You're on the ${plan?.name ?? currentPlanId} plan`, plan: plan?.name ?? currentPlanId })}
                </p>
                <p className="text-[13px] text-black/40 mt-0.5">
                  {t('billing.managed_outside', { defaultValue: 'This plan is managed outside of Stripe billing.' })}
                </p>
              </div>
            </div>
            <span
              className={`text-[10px] font-bold px-2 py-0.5 rounded-full ${
                isOrgActive
                  ? 'bg-emerald-50 text-emerald-700 border border-emerald-200'
                  : 'bg-red-50 text-red-600 border border-red-200'
              }`}
            >
              {isOrgActive ? t('billing.active', { defaultValue: 'Active' }) : t('billing.inactive', { defaultValue: 'Inactive' })}
            </span>
          </div>
        </div>
      )}

      {/* Paid plan cards */}
      {subscription && (
        <div className="grid md:grid-cols-3 gap-5">
          {/* Plan card */}
          <div className="bg-white rounded-2xl nice-shadow overflow-hidden">
            <div className="px-5 py-4 border-b border-black/[0.05]">
              <div className="flex items-center justify-between">
                <p className="text-xs font-semibold text-black/35 uppercase tracking-wider">
                  {t('billing.current_plan', { defaultValue: 'Current plan' })}
                </p>
                <span
                  className={`text-[10px] font-bold px-2 py-0.5 rounded-full ${
                    subscription.cancelAtPeriodEnd
                      ? 'bg-amber-50 text-amber-600 border border-amber-200'
                      : isOrgActive
                        ? 'bg-emerald-50 text-emerald-700 border border-emerald-200'
                        : 'bg-red-50 text-red-600 border border-red-200'
                  }`}
                >
                  {subscription.cancelAtPeriodEnd
                    ? t('billing.canceling', { defaultValue: 'Canceling' })
                    : isOrgActive
                      ? t('billing.active', { defaultValue: 'Active' })
                      : t('billing.inactive', { defaultValue: 'Inactive' })}
                </span>
              </div>
            </div>
            <div className="px-5 py-5 space-y-4">
              {plan && (
                <span className={`inline-flex px-2.5 py-1 text-xs font-semibold rounded-md border ${plan.badge}`}>
                  {planName(t, plan)}
                </span>
              )}
              <div className="flex items-baseline gap-1">
                <span className="text-[36px] font-black leading-none text-black">
                  {getCurrencySymbol(currentPlanId, priceOverrides)}
                  {price}
                </span>
                <span className="text-sm font-medium text-black/30">{t('billing.pricing.per_month')}</span>
              </div>
              <p className="text-[11px] text-black/30 font-medium">
                {subscription.billing === 'annual'
                  ? `${getCurrencySymbol(currentPlanId, priceOverrides)}${price * 12}/yr · ${t('billing.billed_annually', { defaultValue: 'billed annually' })}`
                  : t('billing.billed_monthly', { defaultValue: 'billed monthly' })}
              </p>
            </div>
            <div className="px-5 py-3 border-t border-black/[0.04] bg-black/[0.01] flex items-center justify-between">
              <button
                onClick={onSwitch}
                className="flex items-center gap-1.5 text-[12px] font-semibold text-black/50 hover:text-black/70 transition-colors"
              >
                <Cube size={12} />
                {t('billing.change_plan', { defaultValue: 'Change plan' })}
              </button>
              {!subscription.cancelAtPeriodEnd && currentPlanId !== 'free' && (
                <button
                  onClick={() => setConfirmCancel(true)}
                  disabled={cancelLoading}
                  data-testid="billing-cancel-plan"
                  className="flex items-center gap-1.5 text-[12px] font-medium text-red-400 hover:text-red-600 transition-colors"
                >
                  <X size={12} />
                  {cancelLoading
                    ? t('billing.canceling_ellipsis', { defaultValue: 'Canceling...' })
                    : t('billing.cancel_plan', { defaultValue: 'Cancel plan' })}
                </button>
              )}
            </div>
          </div>

          {/* Billing card */}
          <div className="bg-white rounded-2xl nice-shadow overflow-hidden">
            <div className="px-5 py-4 border-b border-black/[0.05]">
              <p className="text-xs font-semibold text-black/35 uppercase tracking-wider">
                {t('billing.billing', { defaultValue: 'Billing' })}
              </p>
            </div>
            <div className="px-5 py-5 space-y-5">
              <div>
                <p className="text-[11px] font-semibold text-black/30 uppercase tracking-wider">
                  {t('billing.cycle', { defaultValue: 'Cycle' })}
                </p>
                <p className="mt-1 text-sm font-semibold text-black capitalize">{subscription.billing}</p>
              </div>
              <div>
                <p className="text-[11px] font-semibold text-black/30 uppercase tracking-wider">
                  {subscription.cancelAtPeriodEnd
                    ? t('billing.access_until', { defaultValue: 'Access until' })
                    : t('billing.next_payment', { defaultValue: 'Next payment' })}
                </p>
                <p className="mt-1 text-sm font-semibold text-black">{periodEnd ?? 'n/a'}</p>
              </div>
              <div>
                <p className="text-[11px] font-semibold text-black/30 uppercase tracking-wider">
                  {t('billing.status', { defaultValue: 'Status' })}
                </p>
                <p className="mt-1 text-sm font-semibold text-black capitalize">
                  {subscription.cancelAtPeriodEnd ? t('billing.canceling', { defaultValue: 'Canceling' }) : subscription.status}
                </p>
              </div>
            </div>
          </div>

          {/* Included features */}
          {plan && plan.features.length > 0 && (
            <div className="bg-white rounded-2xl nice-shadow overflow-hidden">
              <div className="px-5 py-4 border-b border-black/[0.05]">
                <div className="flex items-center gap-2">
                  <p className="text-xs font-semibold text-black/35 uppercase tracking-wider">
                    {t('billing.included_in', { defaultValue: `Included in ${plan.name}`, plan: planName(t, plan) })}
                  </p>
                  {plan.inheritsFrom && (
                    <span className="text-[10px] font-medium text-black/25">+ {planNameByLabel(t, plan.inheritsFrom)}</span>
                  )}
                </div>
              </div>
              <div className="px-5 py-3">
                <div className="flex flex-wrap gap-1.5">
                  {plan.features.map((f) => (
                    <span
                      key={f.label}
                      className="inline-flex items-center gap-1 px-2 py-0.5 text-[10px] font-medium text-black/45 bg-black/[0.03] rounded-md"
                    >
                      {featureLabel(t, f)}
                      {f.badge ? ` · ${featureBadge(t, f)}` : ''}
                    </span>
                  ))}
                </div>
              </div>
            </div>
          )}
        </div>
      )}

      {/* Next invoice */}
      <BillingSummary
        invoice={upcomingInvoice ?? null}
        accruingUsd={overageUsd}
        hasActivePacks={activePacks.length > 0}
      />

      {/* Usage breakdown */}
      <div className="bg-white rounded-2xl nice-shadow overflow-hidden">
        <div className="px-6 py-5 border-b border-black/[0.05]">
          <h2 className="font-bold text-base tracking-tight text-black">
            {t('billing.usage', { defaultValue: 'Usage' })}
          </h2>
          <p className="text-[11px] text-black/35 font-medium mt-0.5">
            {isFreePlan
              ? t('billing.usage_subtitle_free', {
                  defaultValue: 'Free plans are capped. Upgrade to go past a limit.',
                })
              : t('billing.usage_subtitle_paid', {
                  defaultValue:
                    'Your plan includes these amounts. Going past the member limit is allowed and billed; nothing is blocked.',
                })}
          </p>
        </div>
        <div>
          {features ? (
            // gap-px over a tinted background paints the hairlines between
            // cells, so dividers stay correct however the grid wraps.
            <div className="grid sm:grid-cols-2 lg:grid-cols-3 gap-px bg-black/[0.06]">
              <div className="px-6 py-6 bg-white">
                <UsageBar
                  label={t('billing.courses', { defaultValue: 'Courses' })}
                  icon={<BookOpen size={14} className="text-blue-600" />}
                  usage={features.courses.usage}
                  limit={features.courses.limit}
                  color="bg-blue-50"
                  soft={!isFreePlan}
                />
              </div>

              <div className="px-6 py-6 bg-white">
                <UsageBar
                  label={t('billing.members', { defaultValue: 'Members' })}
                  icon={<Users size={14} className="text-violet-600" />}
                  usage={features.members.usage}
                  limit={features.members.limit}
                  color="bg-violet-50"
                  soft={!isFreePlan}
                  footer={
                    isFreePlan ? undefined : (
                      <p className="text-[11px] font-medium text-black/30">
                        {membersBeyondPlan > 0
                          ? t('billing.members_beyond_plan', {
                              defaultValue: `${includedMembersLabel} included · ${membersBeyondPlan} beyond your plan`,
                              included: includedMembersLabel,
                              beyond: membersBeyondPlan,
                            })
                          : t('billing.members_within_plan', {
                              defaultValue: `${includedMembersLabel} included in your plan`,
                              included: includedMembersLabel,
                            })}
                      </p>
                    )
                  }
                />
                <p className="text-[10px] text-black/25 font-medium mt-1.5">
                  {t('billing.members_hint', {
                    defaultValue: 'Everyone who has joined your organization.',
                  })}
                </p>
              </div>

              {showActiveMembers && (
                <div className="px-6 py-6 bg-white">
                  <UsageBar
                    label={t('billing.active_members', { defaultValue: 'Active members' })}
                    icon={<UserCheck size={14} className="text-emerald-600" />}
                    usage={activeMembers.usage}
                    limit={activeMembers.limit}
                    color="bg-emerald-50"
                    soft
                    footer={
                      overageUnits > 0 ? (
                        <p className="text-[11px] font-semibold text-amber-700">
                          {t('billing.overage_this_month', {
                            defaultValue: `$${overageUsd} this month so far`,
                            amount: overageUsd,
                          })}
                        </p>
                      ) : (
                        <p className="text-[11px] font-medium text-black/30">
                          {t('billing.no_extra_charges', {
                            defaultValue: 'No extra charges this month',
                          })}
                        </p>
                      )
                    }
                  />
                  <p className="text-[10px] text-black/25 font-medium mt-1.5 leading-relaxed">
                    {t('billing.active_members_hint', {
                      defaultValue: `Counted when a member is active on 2+ days this month. The ${includedMembersLabel} seats your plan includes are free; you're billed $1/month for each active member beyond them.`,
                      included: includedMembersLabel,
                    })}
                  </p>
                </div>
              )}

              <div className="px-6 py-6 bg-white">
                <UsageBar
                  label={t('billing.admin_seats', { defaultValue: 'Admin seats' })}
                  icon={<ShieldCheck size={14} className="text-amber-600" />}
                  usage={features.admin_seats.usage}
                  limit={features.admin_seats.limit}
                  color="bg-amber-50"
                />
                <p className="text-[10px] text-black/25 font-medium mt-1.5">
                  {t('billing.admin_seats_hint', {
                    defaultValue: 'Members who can access the dashboard. A subset of your members.',
                  })}
                </p>
              </div>

              {aiCredits && (aiCredits.total_credits === 'unlimited' || aiCredits.total_credits > 0) && (
                <div className="px-6 py-6 bg-white">
                  <UsageBar
                    label={t('billing.ai_credits', { defaultValue: 'AI Credits' })}
                    icon={<AIMark size={16} alt="" />}
                    usage={aiCredits.used_credits}
                    limit={aiCredits.total_credits === 'unlimited' ? 'unlimited' : aiCredits.total_credits}
                    color="bg-violet-50"
                  />
                  {aiCredits.purchased_credits > 0 && (
                    <p className="text-[10px] text-black/25 font-medium mt-1">
                      {t('billing.base_plus_purchased', {
                        defaultValue: `Base: ${aiCredits.base_credits.toLocaleString()} + Purchased: ${aiCredits.purchased_credits.toLocaleString()}`,
                        base: aiCredits.base_credits.toLocaleString(),
                        purchased: aiCredits.purchased_credits.toLocaleString(),
                      })}
                    </p>
                  )}
                  {periodEnd && (
                    <p className="text-[10px] text-black/25 font-medium mt-1.5">
                      {t('billing.credits_reset_on', {
                        defaultValue: `Resets on ${periodEnd}`,
                        date: periodEnd,
                      })}
                    </p>
                  )}
                </div>
              )}
            </div>
          ) : usageError ? (
            <div className="py-8 px-6 text-center">
              <p className="text-sm font-medium text-black/50">
                {t('billing.usage_load_failed', { defaultValue: "Couldn't load usage right now." })}
              </p>
              <button
                onClick={onChanged}
                className="mt-2 text-sm font-semibold text-black/70 hover:text-black underline underline-offset-2"
              >
                {t('common.retry', { defaultValue: 'Retry' })}
              </button>
            </div>
          ) : (
            <div className="py-8 flex items-center justify-center">
              <div className="w-5 h-5 border-2 border-black/10 border-t-black/40 rounded-full animate-spin" />
            </div>
          )}
        </div>
      </div>

      {/* Add-ons (paid plans only) */}
      {!subLoading && currentPlanId !== 'free' && (activePacks.length > 0 || PURCHASABLE_PACKS.length > 0) && (
        <div className="bg-white rounded-2xl nice-shadow overflow-hidden">
          <div className="px-6 py-5 border-b border-black/[0.05]">
            <h2 className="font-bold text-base tracking-tight text-black">
              {t('billing.addons', { defaultValue: 'Add-ons' })}
            </h2>
            <p className="text-[11px] text-black/35 font-medium mt-0.5">
              {t('billing.addons_subtitle', { defaultValue: 'Purchase additional AI credits as monthly subscriptions.' })}
            </p>
          </div>
          <div className="px-6 py-6 space-y-6">
            {/* Active add-ons, read-only (no pack-detail/cancel route in v1) */}
            {activePacks.length > 0 &&
              (() => {
                const grouped = activePacks.reduce((acc: Record<string, any[]>, pack: any) => {
                  acc[pack.pack_id] = acc[pack.pack_id] || []
                  acc[pack.pack_id].push(pack)
                  return acc
                }, {})
                return (
                  <div className="space-y-3">
                    <p className="text-[11px] font-semibold uppercase tracking-widest text-black/25">
                      {t('billing.active_subscriptions', { defaultValue: 'Active subscriptions' })}
                    </p>
                    <div className="grid md:grid-cols-2 gap-3">
                      {Object.entries(grouped).map(([packId, packs]: [string, any[]]) => {
                        const packInfo = PACK_CATALOG.find((p) => p.id === packId)
                        const isAI = packs[0].pack_type === 'ai_credits'
                        const totalQty = packs.reduce((sum: number, p: any) => sum + p.quantity, 0)
                        return (
                          <div key={packId} className="rounded-2xl bg-white nice-shadow overflow-hidden">
                            <div className="px-4 py-4 space-y-3">
                              <div className="flex items-center gap-3">
                                <div className={`p-1.5 rounded-lg ${isAI ? 'bg-violet-50' : 'bg-emerald-50'}`}>
                                  {isAI ? (
                                    <Lightning size={14} className="text-violet-600" />
                                  ) : (
                                    <Users size={14} className="text-emerald-600" />
                                  )}
                                </div>
                                <div className="flex items-center gap-2">
                                  <p className="text-[13px] font-semibold text-black">{packInfo?.label ?? packId}</p>
                                  <span className="text-[10px] font-bold px-1.5 py-0.5 rounded-full bg-black/[0.06] text-black/50">
                                    x{packs.length}
                                  </span>
                                  <span className="text-[10px] font-bold px-1.5 py-0.5 rounded-full bg-emerald-50 text-emerald-600 border border-emerald-200">
                                    {t('billing.active', { defaultValue: 'Active' })}
                                  </span>
                                </div>
                              </div>
                              <div className="flex flex-wrap items-center gap-1.5">
                                <span className="text-[10px] font-semibold px-2 py-0.5 rounded-md bg-black/[0.04] text-black/50">
                                  {totalQty.toLocaleString()} {isAI ? t('billing.credits', { defaultValue: 'credits' }) : t('billing.seats', { defaultValue: 'seats' })}
                                </span>
                                {packInfo && (
                                  <span className="text-[10px] font-semibold px-2 py-0.5 rounded-md bg-black/[0.04] text-black/50">
                                    {getPackCurrencySymbol(packId, packPrices, priceOverrides)}
                                    {getPackPrice(packId, packPrices) * packs.length}/mo
                                  </span>
                                )}
                              </div>
                            </div>
                          </div>
                        )
                      })}
                    </div>
                  </div>
                )
              })()}

            {/* Available add-ons */}
            {PURCHASABLE_PACKS.length > 0 && (
            <div className="space-y-3">
              {activePacks.length > 0 && (
                <p className="text-[11px] font-semibold uppercase tracking-widest text-black/25">
                  {t('billing.available', { defaultValue: 'Available' })}
                </p>
              )}
              <div className="grid md:grid-cols-2 gap-3">
                {PURCHASABLE_PACKS.map((pack) => (
                  <div
                    key={pack.id}
                    className="flex items-center justify-between rounded-2xl bg-white nice-shadow px-4 py-3 hover:shadow-md transition-shadow"
                  >
                    <div className="flex items-center gap-3">
                      <div className={`p-1.5 rounded-lg ${pack.type === 'ai_credits' ? 'bg-violet-50' : 'bg-emerald-50'}`}>
                        {pack.type === 'ai_credits' ? (
                          <Lightning size={14} className="text-violet-600" />
                        ) : (
                          <Users size={14} className="text-emerald-600" />
                        )}
                      </div>
                      <div>
                        <p className="text-[13px] font-semibold text-black">{packLabel(t, pack)}</p>
                        <p className="text-[11px] text-black/30 font-medium">
                          {getPackCurrencySymbol(pack.id, packPrices, priceOverrides)}
                          {getPackPrice(pack.id, packPrices)}/mo {t('billing.per_pack', { defaultValue: 'per pack' })}
                        </p>
                      </div>
                    </div>
                    <button
                      onClick={() => setDisclaimerPack(pack)}
                      disabled={packLoading === pack.id}
                      className="flex items-center gap-1 px-3 py-1.5 bg-black text-white rounded-lg text-[11px] font-bold hover:bg-black/80 transition-colors disabled:opacity-50 cursor-pointer disabled:cursor-not-allowed"
                    >
                      {packLoading === pack.id ? (
                        <span className="w-3 h-3 border-2 border-white/30 border-t-white rounded-full animate-spin" />
                      ) : (
                        <Plus size={11} />
                      )}
                      {t('billing.add', { defaultValue: 'Add' })}
                    </button>
                  </div>
                ))}
              </div>
            </div>
            )}
          </div>
        </div>
      )}

      {/* Invoice history */}
      <div id="billing-invoices" className="scroll-mt-6">
        <InvoiceHistory invoices={invoices ?? []} />
      </div>

      {/* Cancel: what changes, before it happens */}
      <Dialog open={confirmCancel} onOpenChange={(o) => !cancelLoading && setConfirmCancel(o)}>
        <DialogContent className="max-w-lg p-0">
          <div className="px-6 py-5 space-y-4" data-testid="cancel-dialog">
            <DialogTitle asChild>
              <p className="text-[15px] font-bold text-black">
                {t('billing.cancel_flow.title', { plan: plan ? planName(t, plan) : currentPlanId })}
              </p>
            </DialogTitle>
            <p className="text-[13px] text-black/50">
              {periodEnd
                ? t('billing.cancel_flow.until', { date: periodEnd })
                : t('billing.cancel_flow.until_unknown')}
            </p>
            {downgradePreview ? (
              <DowngradePreview preview={downgradePreview} />
            ) : (
              <p className="text-[13px] text-black/50">{t('billing.downgrade_preview.nothing_deleted')}</p>
            )}
            <p className="text-[12px] text-black/40">{t('billing.cancel_flow.restore')}</p>
          </div>
          <div className="px-6 py-4 border-t border-black/[0.05] flex flex-wrap justify-end gap-2">
            <button
              onClick={() => setConfirmCancel(false)}
              className="px-4 py-2 rounded-xl text-[13px] font-semibold bg-black text-white hover:bg-black/80 transition-colors"
            >
              {t('billing.cancel_flow.keep', { plan: plan ? planName(t, plan) : currentPlanId })}
            </button>
            <button
              onClick={handleCancelSubscription}
              disabled={cancelLoading}
              className="px-4 py-2 rounded-xl text-[13px] font-semibold text-red-600 hover:bg-red-50 transition-colors"
              data-testid="cancel-confirm"
            >
              {cancelLoading ? t('billing.canceling_ellipsis', { defaultValue: 'Canceling...' }) : t('billing.cancel_flow.confirm')}
            </button>
          </div>
        </DialogContent>
      </Dialog>

      {/* Disclaimer modal */}
      <Dialog open={!!disclaimerPack} onOpenChange={(o) => !o && setDisclaimerPack(null)}>
        <DialogContent className="max-w-md p-0">
          {disclaimerPack && (
            <div>
              <div className="px-6 py-5 space-y-4">
                <DialogTitle asChild>
                  <div className="flex items-center gap-3">
                    <div className={`p-2 rounded-xl ${disclaimerPack.type === 'ai_credits' ? 'bg-violet-50' : 'bg-emerald-50'}`}>
                      {disclaimerPack.type === 'ai_credits' ? (
                        <Lightning size={18} className="text-violet-600" />
                      ) : (
                        <Users size={18} className="text-emerald-600" />
                      )}
                    </div>
                    <div>
                      <p className="text-[15px] font-bold text-black">
                        {t('billing.add_pack', { defaultValue: `Add ${disclaimerPack.label}`, pack: packLabel(t, disclaimerPack) })}
                      </p>
                      <p className="text-[13px] text-black/40 mt-0.5 font-normal">
                        {getPackCurrencySymbol(disclaimerPack.id, packPrices, priceOverrides)}
                        {getPackPrice(disclaimerPack.id, packPrices)}/mo {t('billing.recurring_subscription', { defaultValue: 'recurring subscription' })}
                      </p>
                    </div>
                  </div>
                </DialogTitle>

                <div className="bg-black/[0.02] rounded-xl px-4 py-3 space-y-2.5">
                  <p className="text-[12px] font-semibold text-black/50">
                    {t('billing.what_youre_getting', { defaultValue: "What you're getting" })}
                  </p>
                  <ul className="space-y-1.5">
                    <li className="text-[12px] text-black/60 flex items-start gap-2">
                      <span className="text-emerald-500 mt-0.5">&#10003;</span>
                      {t('billing.pack_ai_desc', {
                        defaultValue: `${disclaimerPack.quantity.toLocaleString()} additional AI credits added to your organization`,
                        quantity: disclaimerPack.quantity.toLocaleString(),
                      })}
                    </li>
                    <li className="text-[12px] text-black/60 flex items-start gap-2">
                      <span className="text-emerald-500 mt-0.5">&#10003;</span>
                      {t('billing.pack_immediate', { defaultValue: 'Takes effect immediately after payment' })}
                    </li>
                    <li className="text-[12px] text-black/60 flex items-start gap-2">
                      <span className="text-emerald-500 mt-0.5">&#10003;</span>
                      {t('billing.pack_cancel_anytime', { defaultValue: 'Cancel anytime; stays active until end of billing period' })}
                    </li>
                    {disclaimerPack.type === 'ai_credits' && (
                      <li className="text-[12px] text-black/60 flex items-start gap-2">
                        <span className="text-emerald-500 mt-0.5">&#10003;</span>
                        {t('billing.pack_credits_reset', { defaultValue: 'Credits reset each billing cycle' })}
                      </li>
                    )}
                  </ul>
                </div>

                {aiCredits && disclaimerPack.type === 'ai_credits' && (
                  <div className="bg-black/[0.02] rounded-xl px-4 py-3">
                    <p className="text-[11px] font-semibold text-black/40 uppercase tracking-wider mb-1.5">
                      {t('billing.after_purchase', { defaultValue: 'After purchase' })}
                    </p>
                    <p className="text-[13px] font-semibold text-black">
                      {t('billing.ai_credits', { defaultValue: 'AI Credits' })}:{' '}
                      {aiCredits.total_credits === 'unlimited' ? t('billing.unlimited', { defaultValue: 'Unlimited' }) : aiCredits.total_credits.toLocaleString()}
                      <span className="text-emerald-600">
                        {' '}
                        → {aiCredits.total_credits === 'unlimited' ? t('billing.unlimited', { defaultValue: 'Unlimited' }) : (aiCredits.total_credits + disclaimerPack.quantity).toLocaleString()}
                      </span>
                    </p>
                  </div>
                )}

                <p className="text-[11px] text-black/30 font-medium">
                  {t('billing.pack_redirect_notice', { defaultValue: "You'll be redirected to Stripe to complete payment. You can purchase multiple packs of the same type." })}
                </p>
              </div>
              <div className="px-6 py-4 border-t border-black/[0.05] bg-black/[0.01] flex items-center justify-end gap-3">
                <button
                  onClick={() => setDisclaimerPack(null)}
                  className="px-4 py-2 text-[13px] font-semibold text-black/50 hover:text-black/70 rounded-xl hover:bg-black/[0.04] transition-colors"
                >
                  {t('billing.cancel', { defaultValue: 'Cancel' })}
                </button>
                <button
                  onClick={handleConfirmPurchase}
                  className="flex items-center gap-2 px-5 py-2 bg-black text-white rounded-xl text-[13px] font-semibold hover:bg-black/80 transition-colors"
                >
                  <ArrowSquareOut size={13} />
                  {t('billing.continue_to_payment', { defaultValue: 'Continue to payment' })}
                </button>
              </div>
            </div>
          )}
        </DialogContent>
      </Dialog>
    </div>
  )
}
