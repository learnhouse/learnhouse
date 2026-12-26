import React from 'react'

// OSS stub: messages require Enterprise Edition.
const OFF = {
  enabled: false,
  connected: false,
  orgId: undefined as number | undefined,
  userId: undefined as number | undefined,
  token: undefined as string | undefined,
  unreadTotal: 0,
}

export function useMessagingEnabled(): boolean {
  return false
}

export function useMessaging() {
  return OFF
}

export function MessagingProvider({ children }: { children: React.ReactNode; orgslug?: string }) {
  return <>{children}</>
}
