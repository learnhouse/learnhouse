'use client'
import BackofficeShell from '@ee/components/Backoffice/Shell/BackofficeShell'
import BackofficeAuthorization from '@ee/components/Backoffice/Security/BackofficeAuthorization'
import React from 'react'
import MainContent from '@components/Objects/Accessibility/MainContent'

export default function BackofficeDashboardLayout({
  children,
}: {
  children: React.ReactNode
}) {
  return (
    <BackofficeAuthorization>
      {/* The shell draws the header and nav; the landmark wraps only the page. */}
      <BackofficeShell>
        <MainContent>{children}</MainContent>
      </BackofficeShell>
    </BackofficeAuthorization>
  )
}
