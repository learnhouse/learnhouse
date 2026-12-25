import type React from 'react'
import { Handshake, UsersThree, CurrencyCircleDollar, GraduationCap, ChatsCircle } from '@phosphor-icons/react'
import type { OnboardingIntent } from '@components/Hooks/useOnboarding'

// What an admin can say they are here for. Text lives in locales under
// onboarding.intent.* (label, hint).
export const INTENTS: { id: OnboardingIntent; icon: React.ElementType }[] = [
  { id: 'customers', icon: Handshake },
  { id: 'team', icon: UsersThree },
  { id: 'sell', icon: CurrencyCircleDollar },
  { id: 'school', icon: GraduationCap },
  { id: 'community', icon: ChatsCircle },
]
