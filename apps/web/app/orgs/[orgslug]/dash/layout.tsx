import { Metadata } from 'next'
import React from 'react'
import ClientAdminLayout from './ClientAdminLayout'
import AdminStrings from '@components/Contexts/AdminStrings'

export const metadata: Metadata = {
  title: 'LearnHouse Dashboard',
  robots: { index: false, follow: false },
}

async function DashboardLayout(
  props: {
    children: React.ReactNode
    params: Promise<any>
  }
) {
  const params = await props.params;

  const {
    children
  } = props;

  return (
    <>
      <AdminStrings>
        <ClientAdminLayout
          params={params}>
          {children}
        </ClientAdminLayout>
      </AdminStrings>
    </>
  )
}

export default DashboardLayout
