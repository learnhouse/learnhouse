import {
  ArrowsLeftRight, Browser, Certificate, ChartLineUp, Code, GraduationCap, Key, Lock, Package, Plugs, UserSwitch, VideoCamera, WebhooksLogo,
} from '@phosphor-icons/react'
import type { Icon as PhosphorIcon } from '@phosphor-icons/react'
import { getDeploymentMode } from '@services/config/config'
import { isFeatureAvailable } from '@services/plans/plans'
import { areBadgesAvailable } from '@ee/components/Badges/availability'
import { isCrmAvailable } from '@ee/components/Integrations/availability'
import type { Brand } from './brandLogos'
import type { IntegrationKey } from './types'

// Everything LearnHouse connects to, in the order of the page. Only what
// works today belongs here: each entry opens the screen where it is set up.
// Names and sentences are in the `integrations` strings, by key.

export interface IntegrationEntry {
  key: IntegrationKey
  /** Where it is set up, under the organization's address. */
  href: string
  /** Its own mark, or a plain icon for a standard or a tool of ours. */
  logo: Brand | PhosphorIcon
  /** The services it works with, shown as marks next to the name. */
  worksWith?: Brand[]
  /** Other names people look for. Not shown, so not translated. */
  keywords?: string
  /** Teaching tools, open to anyone who makes courses. The rest is for people
   *  who run the organization. */
  forTeachers?: boolean
  /** What the button says when it is not "Set up" or "Manage". */
  action?: 'import' | 'open_courses'
  /** False where this installation doesn't include it. */
  available?: () => boolean
}

export type IntegrationGroup = 'content' | 'badges' | 'sales' | 'live' | 'automation' | 'learning_systems' | 'sign_in'

export const INTEGRATIONS: { group: IntegrationGroup; entries: IntegrationEntry[] }[] = [
  {
    group: 'content',
    entries: [
      {
        key: 'embeds',
        href: '/dash/courses',
        logo: Browser,
        worksWith: ['youtube', 'vimeo', 'figma', 'spotify'],
        keywords: 'h5p loom google docs slides sheets forms codepen codesandbox miro canva desmos geogebra embed iframe video',
        forTeachers: true,
        action: 'open_courses',
      },
      {
        key: 'lms_import',
        href: '/dash/courses?import=lms',
        logo: ArrowsLeftRight,
        worksWith: ['moodle', 'canvas'],
        keywords: 'moodle canvas blackboard brightspace d2l open edx common cartridge imscc mbz migrate migration lms',
        forTeachers: true,
        action: 'import',
      },
      {
        key: 'scorm',
        href: '/dash/courses?import=scorm',
        logo: Package,
        keywords: 'scorm 1.2 2004 articulate storyline rise captivate ispring package',
        forTeachers: true,
        action: 'import',
        available: () => isFeatureAvailable('scorm'),
      },
    ],
  },
  {
    group: 'badges',
    entries: [
      {
        key: 'credly',
        href: '/dash/org/settings/badges',
        logo: 'credly',
        worksWith: ['linkedin'],
        keywords: 'badges certificates acclaim pearson credentials share',
        available: areBadgesAvailable,
      },
      {
        key: 'accredible',
        href: '/dash/org/settings/badges',
        logo: Certificate,
        worksWith: ['linkedin'],
        keywords: 'badges certificates credential.net credentials share',
        available: areBadgesAvailable,
      },
      {
        key: 'openbadges',
        href: '/dash/org/settings/badges',
        logo: 'openbadges',
        worksWith: ['linkedin'],
        keywords: 'open badges ob 2.0 imsglobal 1edtech badgr canvas credentials backpack wallet certificates share',
        available: areBadgesAvailable,
      },
    ],
  },
  {
    group: 'sales',
    entries: [
      { key: 'stripe', href: '/dash/payments/settings', logo: 'stripe', keywords: 'payments checkout card', available: () => isFeatureAvailable('payments') },
      { key: 'hubspot', href: '/dash/org/settings/integrations?provider=hubspot', logo: 'hubspot', keywords: 'crm contacts', available: isCrmAvailable },
      { key: 'salesforce', href: '/dash/org/settings/integrations?provider=salesforce', logo: 'salesforce', keywords: 'crm contacts', available: isCrmAvailable },
      {
        key: 'website_tags',
        href: '/dash/org/settings/other',
        logo: Code,
        worksWith: ['google_analytics', 'google_tag_manager', 'meta'],
        keywords: 'script pixel tracking analytics plausible posthog matomo hotjar intercom crisp chat widget facebook ads',
      },
    ],
  },
  {
    group: 'live',
    entries: [
      { key: 'google_meet', href: '/dash/live-sessions/settings', logo: 'google_meet', keywords: 'google calendar invites video', available: () => isFeatureAvailable('live_sessions') },
      { key: 'zoom', href: '/dash/live-sessions/settings', logo: 'zoom', keywords: 'video meeting', available: () => isFeatureAvailable('live_sessions') },
      {
        key: 'meeting_links',
        href: '/dash/live-sessions/settings',
        logo: VideoCamera,
        worksWith: ['webex', 'bigbluebutton'],
        keywords: 'video meeting link',
        available: () => isFeatureAvailable('live_sessions'),
      },
    ],
  },
  {
    group: 'automation',
    entries: [
      { key: 'webhooks', href: '/dash/developers/automations', logo: WebhooksLogo, worksWith: ['zapier', 'make', 'n8n'], keywords: 'automation events slack' },
      { key: 'api', href: '/dash/developers/api', logo: Key, keywords: 'rest token developer sdk' },
      { key: 'atlas_tools', href: '/dash/org/settings/ai', logo: Plugs, keywords: 'mcp server ai tools data', available: () => getDeploymentMode() !== 'oss' },
    ],
  },
  {
    group: 'learning_systems',
    entries: [
      {
        key: 'lti',
        href: '/dash/developers/lti',
        logo: GraduationCap,
        worksWith: ['moodle', 'canvas'],
        keywords: 'lti 1.3 moodle canvas blackboard brightspace sakai schoology grades lms',
        available: () => isFeatureAvailable('lti'),
      },
      {
        key: 'xapi',
        href: '/dash/developers/xapi',
        logo: ChartLineUp,
        keywords: 'xapi tin can cmi5 lrs learning record store learning locker scorm cloud watershed veracity',
        available: () => isFeatureAvailable('xapi'),
      },
    ],
  },
  {
    group: 'sign_in',
    entries: [
      {
        key: 'sso',
        href: '/dash/developers/sso',
        logo: Lock,
        worksWith: ['okta', 'microsoft', 'google'],
        keywords: 'sso saml oidc openid entra azure active directory keycloak workos login',
        available: () => isFeatureAvailable('sso'),
      },
      {
        key: 'scim',
        href: '/dash/users/settings/provisioning',
        logo: UserSwitch,
        worksWith: ['okta', 'microsoft'],
        keywords: 'scim provisioning directory sync entra azure hr',
        available: () => isFeatureAvailable('scim'),
      },
    ],
  },
]
