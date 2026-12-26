'use client'
import React from 'react'
import ListShortcuts from '@components/Objects/Shortcuts/ListShortcuts'
import RequiredTrainingSection from '@ee/components/HR/Training/RequiredTrainingSection'
import HomeLanding from '@ee/components/LandingPages/public/HomeLanding'

// Organization/WebSite structured data comes from the server `@seo` slot.
export default function HomeClient({ orgslug }: { orgslug: string }) {
  return (
    <div className="w-full">
      <ListShortcuts />
      {/* The member's required training (EE; renders nothing otherwise). */}
      <RequiredTrainingSection orgslug={orgslug} />
      <HomeLanding orgslug={orgslug} />
    </div>
  )
}
