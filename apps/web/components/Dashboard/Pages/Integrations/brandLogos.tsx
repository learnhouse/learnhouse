import React from 'react'
import {
  SiBigbluebutton, SiCanvas, SiCanvasHex, SiClaude, SiClaudeHex, SiClaudecode, SiClaudecodeHex, SiCredly, SiCredlyHex, SiCursor, SiGoogleanalytics,
  SiGoogleanalyticsHex, SiGoogletagmanager, SiGoogletagmanagerHex, SiHubspot, SiHubspotHex, SiMake, SiMakeHex, SiMeta, SiMetaHex,
  SiMoodle, SiMoodleHex, SiN8n, SiN8nHex, SiOpenbadges, SiOpenbadgesHex, SiOkta, SiOktaHex, SiSpotify, SiSpotifyHex, SiStripe, SiStripeHex, SiVimeo, SiVimeoHex,
  SiWebex, SiYoutube, SiYoutubeHex, SiZapier, SiZapierHex, SiZoom, SiZoomHex,
} from '@icons-pack/react-simple-icons'
import { LinkedinLogo } from '@phosphor-icons/react'

// The services' own marks, shown small next to their names the way an
// integration directory does. Marks that are black follow the text color, so
// they stay visible in dark mode.

type Mark = React.ComponentType<{ size?: number; color?: string; title?: string }>

const svg = (path: string, color?: string): Mark =>
  function BrandMark({ size = 20 }) {
    return (
      <svg width={size} height={size} viewBox="0 0 24 24" fill={color ?? 'currentColor'} aria-hidden="true">
        <path d={path} />
      </svg>
    )
  }

const simple = (Icon: Mark, color?: string, scale = 1): Mark =>
  function BrandMark({ size = 20 }) {
    return (
      <span aria-hidden="true" className="inline-flex">
        <Icon size={size * scale} color={color ?? 'currentColor'} title="" />
      </span>
    )
  }

const OPENAI =
  'M9.205 8.658v-2.26c0-.19.072-.333.238-.428l4.543-2.616c.619-.357 1.356-.523 2.117-.523 2.854 0 4.662 2.212 4.662 4.566 0 .167 0 .357-.024.547l-4.71-2.759a.797.797 0 00-.856 0l-5.97 3.473zm10.609 8.8V12.06c0-.333-.143-.57-.429-.737l-5.97-3.473 1.95-1.118a.433.433 0 01.476 0l4.543 2.617c1.309.76 2.189 2.378 2.189 3.948 0 1.808-1.07 3.473-2.76 4.163zM7.802 12.703l-1.95-1.142c-.167-.095-.239-.238-.239-.428V5.899c0-2.545 1.95-4.472 4.591-4.472 1 0 1.927.333 2.712.928L8.23 5.067c-.285.166-.428.404-.428.737v6.898zM12 15.128l-2.795-1.57v-3.33L12 8.658l2.795 1.57v3.33L12 15.128zm1.796 7.23c-1 0-1.927-.332-2.712-.927l4.686-2.712c.285-.166.428-.404.428-.737v-6.898l1.974 1.142c.167.095.238.238.238.428v5.233c0 2.545-1.974 4.472-4.614 4.472zm-5.637-5.303l-4.544-2.617c-1.308-.761-2.188-2.378-2.188-3.948A4.482 4.482 0 014.21 6.327v5.423c0 .333.143.571.428.738l5.947 3.449-1.95 1.118a.432.432 0 01-.476 0zm-.262 3.9c-2.688 0-4.662-2.021-4.662-4.519 0-.19.024-.38.047-.57l4.686 2.71c.286.167.571.167.856 0l5.97-3.448v2.26c0 .19-.07.333-.237.428l-4.543 2.616c-.619.357-1.356.523-2.117.523zm5.899 2.83a5.947 5.947 0 005.827-4.756C22.287 18.339 24 15.84 24 13.296c0-1.665-.713-3.282-1.998-4.448.119-.5.19-.999.19-1.498 0-3.401-2.759-5.947-5.946-5.947-.642 0-1.26.095-1.88.31A5.962 5.962 0 0010.205 0a5.947 5.947 0 00-5.827 4.757C1.713 5.447 0 7.945 0 10.49c0 1.666.713 3.283 1.998 4.448-.119.5-.19 1-.19 1.499 0 3.401 2.759 5.946 5.946 5.946.642 0 1.26-.095 1.88-.309a5.96 5.96 0 004.162 1.713z'

const SALESFORCE =
  'M10.006 5.415a4.195 4.195 0 013.045-1.306c1.56 0 2.954.9 3.69 2.205.63-.3 1.35-.45 2.1-.45 2.85 0 5.159 2.34 5.159 5.22s-2.31 5.22-5.176 5.22c-.345 0-.69-.044-1.02-.104a3.75 3.75 0 01-3.3 1.95c-.6 0-1.155-.15-1.65-.375A4.314 4.314 0 018.88 20.4a4.302 4.302 0 01-4.05-2.82c-.27.062-.54.076-.825.076-2.204 0-4.005-1.8-4.005-4.05 0-1.5.811-2.805 2.01-3.51-.255-.57-.39-1.2-.39-1.846 0-2.58 2.1-4.65 4.65-4.65 1.53 0 2.85.705 3.72 1.8'

/** Marks that are several colors, drawn from their shapes. */
const layered = (viewBox: string, layers: [color: string, path: string][]): Mark =>
  function BrandMark({ size = 20 }) {
    return (
      <svg width={size} height={size} viewBox={viewBox} aria-hidden="true">
        {layers.map(([color, path]) => (
          <path key={color} fill={color} d={path} />
        ))}
      </svg>
    )
  }

const MicrosoftMark = layered('0 0 24 24', [
  ['#F1511B', 'M1 1h10.4v10.4H1z'],
  ['#80CC28', 'M12.6 1H23v10.4H12.6z'],
  ['#00ADEF', 'M1 12.6h10.4V23H1z'],
  ['#FBBC09', 'M12.6 12.6H23V23H12.6z'],
])

const GoogleMark = layered('0 0 48 48', [
  ['#EA4335', 'M24 9.5c3.54 0 6.71 1.22 9.21 3.6l6.85-6.85C35.9 2.38 30.47 0 24 0 14.62 0 6.51 5.38 2.56 13.22l7.98 6.19C12.43 13.72 17.74 9.5 24 9.5z'],
  ['#4285F4', 'M46.98 24.55c0-1.57-.15-3.09-.38-4.55H24v9.02h12.94c-.58 2.96-2.26 5.48-4.78 7.18l7.73 6c4.51-4.18 7.09-10.36 7.09-17.65z'],
  ['#FBBC05', 'M10.53 28.59c-.48-1.45-.76-2.99-.76-4.59s.27-3.14.76-4.59l-7.98-6.19C.92 16.46 0 20.12 0 24c0 3.88.92 7.54 2.56 10.78l7.97-6.19z'],
  ['#34A853', 'M24 48c6.48 0 11.93-2.13 15.89-5.81l-7.73-6c-2.15 1.45-4.92 2.3-8.16 2.3-6.26 0-11.57-4.22-13.47-9.91l-7.98 6.19C6.51 42.62 14.62 48 24 48z'],
])

const GoogleMeetMark = layered('0 -7.75 87.5 87.5', [
  ['#00832D', 'M49.5 36l8.53 9.75 11.47 7.33 2-17.02-2-16.64-11.69 6.44z'],
  ['#0066DA', 'M0 51.5V66c0 3.315 2.685 6 6 6h14.5l3-10.96-3-9.54-9.95-3z'],
  ['#E94235', 'M20.5 0L0 20.5l10.55 3 9.95-3 2.95-9.41z'],
  ['#2684FC', 'M20.5 20.5H0v31h20.5z'],
  ['#00AC47', 'M82.6 8.68L69.5 19.42v33.66l13.16 10.79c1.97 1.54 4.85.135 4.85-2.37V11c0-2.535-2.945-3.925-4.91-2.32zM49.5 36v15.5h-29V72h43c3.315 0 6-2.685 6-6V53.08z'],
  ['#FFBA00', 'M63.5 0h-43v20.5h29V36l20-16.57V6c0-3.315-2.685-6-6-6z'],
])

const FigmaMark = layered('-9.5 0 57 57', [
  ['#1ABCFE', 'M19 28.5a9.5 9.5 0 1 1 19 0 9.5 9.5 0 0 1-19 0z'],
  ['#0ACF83', 'M0 47.5A9.5 9.5 0 0 1 9.5 38H19v9.5a9.5 9.5 0 1 1-19 0z'],
  ['#FF7262', 'M19 0v19h9.5a9.5 9.5 0 1 0 0-19H19z'],
  ['#F24E1E', 'M0 9.5A9.5 9.5 0 0 0 9.5 19H19V0H9.5A9.5 9.5 0 0 0 0 9.5z'],
  ['#A259FF', 'M0 28.5A9.5 9.5 0 0 0 9.5 38H19V19H9.5A9.5 9.5 0 0 0 0 28.5z'],
])

function VSCodeMark({ size = 20 }: { size?: number }) {
  return <img src="/vscode_logo.svg" width={size} height={size} alt="" />
}

function LinkedInMark({ size = 20 }: { size?: number }) {
  return <LinkedinLogo size={size} weight="fill" color="#0A66C2" aria-hidden="true" />
}

const BRANDS = {
  claude: { name: 'Claude', Mark: simple(SiClaude, SiClaudeHex) },
  claude_code: { name: 'Claude Code', Mark: simple(SiClaudecode, SiClaudecodeHex) },
  chatgpt: { name: 'ChatGPT', Mark: svg(OPENAI) },
  codex: { name: 'Codex', Mark: svg(OPENAI) },
  // Grok Build was called Cursor. It kept its logo.
  cursor: { name: 'Grok Build', Mark: simple(SiCursor) },
  vscode: { name: 'VS Code', Mark: VSCodeMark },
  stripe: { name: 'Stripe', Mark: simple(SiStripe, SiStripeHex) },
  hubspot: { name: 'HubSpot', Mark: simple(SiHubspot, SiHubspotHex) },
  salesforce: { name: 'Salesforce', Mark: svg(SALESFORCE, '#00A1E0') },
  google_meet: { name: 'Google Meet', Mark: GoogleMeetMark },
  // A wordmark, so it needs more room than the square marks.
  zoom: { name: 'Zoom', Mark: simple(SiZoom, SiZoomHex, 1.5) },
  webex: { name: 'Webex', Mark: simple(SiWebex) },
  bigbluebutton: { name: 'BigBlueButton', Mark: simple(SiBigbluebutton) },
  youtube: { name: 'YouTube', Mark: simple(SiYoutube, SiYoutubeHex) },
  vimeo: { name: 'Vimeo', Mark: simple(SiVimeo, SiVimeoHex) },
  figma: { name: 'Figma', Mark: FigmaMark },
  spotify: { name: 'Spotify', Mark: simple(SiSpotify, SiSpotifyHex) },
  moodle: { name: 'Moodle', Mark: simple(SiMoodle, SiMoodleHex) },
  canvas: { name: 'Canvas', Mark: simple(SiCanvas, SiCanvasHex) },
  zapier: { name: 'Zapier', Mark: simple(SiZapier, SiZapierHex) },
  make: { name: 'Make', Mark: simple(SiMake, SiMakeHex) },
  n8n: { name: 'n8n', Mark: simple(SiN8n, SiN8nHex) },
  google_analytics: { name: 'Google Analytics', Mark: simple(SiGoogleanalytics, SiGoogleanalyticsHex) },
  google_tag_manager: { name: 'Google Tag Manager', Mark: simple(SiGoogletagmanager, SiGoogletagmanagerHex) },
  meta: { name: 'Meta', Mark: simple(SiMeta, SiMetaHex) },
  // A wordmark, like Zoom's.
  credly: { name: 'Credly', Mark: simple(SiCredly, SiCredlyHex, 1.5) },
  openbadges: { name: 'Open Badges', Mark: simple(SiOpenbadges, SiOpenbadgesHex) },
  linkedin: { name: 'LinkedIn', Mark: LinkedInMark },
  okta: { name: 'Okta', Mark: simple(SiOkta, SiOktaHex) },
  microsoft: { name: 'Microsoft', Mark: MicrosoftMark },
  google: { name: 'Google', Mark: GoogleMark },
} satisfies Record<string, { name: string; Mark: Mark }>

export type Brand = keyof typeof BRANDS

export const brandName = (brand: Brand) => BRANDS[brand].name

export function BrandLogo({ brand, size = 20 }: { brand: Brand; size?: number }) {
  const { Mark } = BRANDS[brand]
  return <Mark size={size} />
}

const TILE = 'w-10 h-10 rounded-xl shrink-0 bg-white ring-1 ring-neutral-900/[0.07] shadow-[0_1px_2px_rgba(0,0,0,0.04)] inline-flex items-center justify-center text-neutral-900'

/** The square a logo or an icon sits in at the start of a row. */
export function LogoTile({ children }: { children: React.ReactNode }) {
  return <span className={TILE}>{children}</span>
}

/** The services one integration works with, as a short strip of marks. */
export function BrandStrip({ brands }: { brands: Brand[] }) {
  return (
    <span role="img" aria-label={brands.map(brandName).join(', ')} title={brands.map(brandName).join(', ')} className="inline-flex items-center gap-1.5 text-neutral-900">
      {brands.map((brand) => (
        <BrandLogo key={brand} brand={brand} size={15} />
      ))}
    </span>
  )
}
