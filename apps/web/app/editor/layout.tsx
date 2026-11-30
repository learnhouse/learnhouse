import React from 'react'
import AdminStrings from '@components/Contexts/AdminStrings'

// The editors need the admin-only English strings (see AdminStrings).
export default function EditorLayout({ children }: { children: React.ReactNode }) {
  return <AdminStrings>{children}</AdminStrings>
}
