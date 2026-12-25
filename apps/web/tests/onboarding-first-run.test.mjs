import { describe, expect, test } from 'bun:test'
import { readFileSync, readdirSync } from 'node:fs'
import { join } from 'node:path'

// A new organization opens on Home, led by its first course. No welcome
// screen, launch plan or videos, and nothing nudges toward a plan or payments.
const root = join(import.meta.dir, '..')
const read = (p) => readFileSync(join(root, p), 'utf8')
const dir = (p) => readdirSync(join(root, p)).filter((f) => /\.tsx?$/.test(f)).map((f) => `${p}/${f}`)

const onboardingFiles = [
  ...dir('components/Dashboard/Onboarding'),
  ...dir('components/Onboarding').filter((f) => !f.endsWith('PlanPicker.tsx')),
  'app/(hub)/new/page.tsx',
]

describe('first run', () => {
  test('Home has no welcome, launch plan or videos in the way', () => {
    const home = read('components/Dashboard/Home/DashboardHome.tsx')
    const layout = read('app/orgs/[orgslug]/dash/ClientAdminLayout.tsx')
    for (const gone of ['Welcome', 'OnboardingHomeCard', 'OnboardingVideo', 'LaunchPlan']) {
      expect(home).not.toContain(`<${gone}`)
      expect(layout).not.toContain(`<${gone}`)
    }
  })

  test('links in reminder emails to the old checklist lead to Home', () => {
    expect(read('app/orgs/[orgslug]/dash/onboarding/page.tsx')).toContain("redirect('/dash')")
  })

  test('/new no longer skips the tour', () => {
    expect(read('app/(hub)/new/page.tsx')).not.toContain('welcome_seen')
  })

  test('no plan picker, upgrade or plan badges anywhere in onboarding', () => {
    for (const f of onboardingFiles) {
      const src = read(f)
      // /new keeps one getUpgradeUrl: a plan already chosen on the pricing page
      // (?plan=) goes to checkout after the org exists. Nothing is offered there.
      const banned = ['PlanPicker', 'openPlanPicker', 'billing.catalog', 'requiredPlan', 'see_plans', ...(f.endsWith('new/page.tsx') ? [] : ['getUpgradeUrl'])]
      for (const bad of banned) {
        expect(`${f}: ${src.includes(bad) ? bad : ''}`).toBe(`${f}: `)
      }
    }
  })

  test('the plan picker lives on Settings → Overview', () => {
    expect(read('components/Dashboard/Pages/Org/OrgEditPlanUsage/OrgEditPlanUsage.tsx')).toContain('ComparePlansButton')
  })
})
