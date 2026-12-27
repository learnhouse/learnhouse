'use client';
import DashLeftMenu from '@components/Dashboard/Menus/DashLeftMenu';
import DashMobileMenu from '@components/Dashboard/Menus/DashMobileMenu';
import OnboardingTracker from '@components/Dashboard/Onboarding/OnboardingTracker';
import PageTransition from '@components/Dashboard/Shared/PageTransition';
import LicenseBanner from '@components/License/LicenseBanner';
import AdminAuthorization from '@components/Security/AdminAuthorization'
import { SessionGate } from '@components/Contexts/LHSessionContext'
import { CommandPaletteProvider } from '@components/Dashboard/CommandPalette/CommandPaletteContext'
import CommandPalette from '@components/Dashboard/CommandPalette/CommandPalette'
import { UpgradeModalProvider } from '@components/Dashboard/Shared/PlanRestricted/UpgradeModalContext'
import { AtlasMiniProvider } from '@ee/components/Atlas/AtlasMiniContext'
import { ActivitySidePanelProvider } from '@components/Objects/Activities/ActivityPreview/ActivitySidePanel'
import React from 'react'
import { usePathname } from 'next/navigation'
import { useMediaQuery } from 'usehooks-ts';
import useAdminStatus from '@components/Hooks/useAdminStatus'



function ClientAdminLayout({
    children,
}: {
    children: React.ReactNode
    // Accepted (the server layout passes it) but unused here.
    params?: any
}) {
    const isMobile = useMediaQuery('(max-width: 1023px)')
    const pathname = usePathname()
    const { isAdmin } = useAdminStatus() as any
    // A manager who is not an admin opens "My team" without the admin chrome.
    const memberOnly = isAdmin === false && ['/dash/my-team', '/dash/my-groups'].some((p) => pathname === p || !!pathname?.startsWith(`${p}/`))

    if (memberOnly) {
        return (
            <SessionGate>
                <AdminAuthorization authorizationMode="page">
                    <UpgradeModalProvider>
                        <div translate="no" className="notranslate min-h-screen bg-[#f8f8f8]">{children}</div>
                    </UpgradeModalProvider>
                </AdminAuthorization>
            </SessionGate>
        )
    }

    return (
        <SessionGate>
            <AdminAuthorization authorizationMode="page">
                <CommandPaletteProvider>
                    <UpgradeModalProvider>
                        <AtlasMiniProvider>
                        <ActivitySidePanelProvider>
                            {isMobile && <DashMobileMenu />}
                            {/* Built-in page translation (Chrome/Edge/Firefox) swaps text
                                nodes out from under React. On the editor, where nodes are
                                constantly inserted and moved, that desyncs the two trees
                                and the next render dies on "insertBefore ... not a child of
                                this node", taking the whole page with it. The dashboard is
                                already translated by i18n, so opting it out costs nothing.
                                Public course pages stay translatable.
                                isolate: the sidebar is layered over the page (its corner
                                overlaps it) without rising above portalled dialogs. */}
                            <div translate="no" className="notranslate isolate flex flex-col lg:flex-row min-h-screen bg-[#f8f8f8]">
                                {!isMobile && <DashLeftMenu />}
                                {/* Bottom padding: the phone tab bar's height. On desktop
                                    styles/globals.css insets the page instead. */}
                                <div className="lh-dash-main flex flex-col w-full min-w-0 relative isolate max-lg:pb-[var(--lh-mobile-nav-h)]">
                                    {/* Self-hosted Enterprise license notices, admins only; nothing elsewhere. */}
                                    <LicenseBanner />
                                    {children}
                                    <OnboardingTracker />
                                </div>
                                <CommandPalette />
                                <PageTransition />
                            </div>
                        </ActivitySidePanelProvider>
                        </AtlasMiniProvider>
                    </UpgradeModalProvider>
                </CommandPaletteProvider>
            </AdminAuthorization>
        </SessionGate>
    )
}

export default ClientAdminLayout
