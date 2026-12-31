import Image from 'next/image'
import Link from 'next/link'
import lrnTextLogo from '@public/lrn-text.svg'
import React from 'react'
import { useTranslation } from 'react-i18next'
import { useShowLearnHouseBranding } from '@components/Hooks/useLearnHouseBranding'
import { usePlan } from '@components/Hooks/usePlan'
import { brandsEmbeddedPages } from '@/lib/branding'
import { COPYRIGHT } from '@/lib/copyright'
import { useMessaging } from '@ee/components/Messaging/MessagingProvider'

/** `chromeless`: the page was opened with chrome=none, without menu and footer. */
function Watermark({ chromeless = false }: { chromeless?: boolean }) {
    const { t } = useTranslation()

    const showWatermark = useShowLearnHouseBranding()
    const plan = usePlan()
    // The chat dock owns the bottom-right corner when it's on screen.
    const { enabled: messaging, token } = useMessaging()
    const besideDock = !chromeless && messaging && Boolean(token)
    if (!showWatermark || (chromeless && !brandsEmbeddedPages(plan))) return null

    return (
        <div className={`fixed bottom-[calc(2rem+var(--lh-mobile-nav-h,0px))] end-8 z-50 ${besideDock ? 'md:end-auto md:start-8' : ''}`}>
            <Link data-lh-badge="" title={COPYRIGHT} href={`https://www.learnhouse.app/?source=in-app`} className="flex items-center cursor-pointer bg-white/80 backdrop-blur-lg text-gray-700 rounded-2xl p-2 light-shadow text-xs px-5 font-semibold space-x-2">
                <p>{t('common.made_with')}</p>
                <Image unoptimized src={lrnTextLogo} alt="LearnHouse" quality={100} width={95} />
            </Link>
        </div>
    )
}

export default Watermark
