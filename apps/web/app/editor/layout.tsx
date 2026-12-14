import React from 'react'
import AdminStrings from '@components/Contexts/AdminStrings'
import MainContent from '@components/Objects/Accessibility/MainContent'

// The editors need the admin-only English strings (see AdminStrings). The
// landmark sits outside: it renders no strings of its own.
export default function EditorLayout({ children }: { children: React.ReactNode }) {
  return (
    <MainContent>
      <AdminStrings>{children}</AdminStrings>
    </MainContent>
  )
}
