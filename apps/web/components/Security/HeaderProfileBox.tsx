'use client'
import React, { useMemo } from 'react'

import Link from 'next/link'
import { Crown, Shield, User, Users, SignOut, CaretDown, Globe, Check, ShoppingBag, House, Buildings, Plus, CreditCard } from '@phosphor-icons/react'
import UserAvatar from '@components/Objects/UserAvatar'
import useAdminStatus, { seesPlatformHubFromSession } from '@components/Hooks/useAdminStatus'
import { useLHSession } from '@components/Contexts/LHSessionContext'
import { useOrg } from '@components/Contexts/OrgContext'
import { getUriWithOrg, getMainDomainUri, isMultiOrgModeEnabled } from '@services/config/config'
import OrgSquareLogo from '@components/Objects/Org/OrgSquareLogo'
import Tooltip from '@components/Objects/StyledElements/Tooltip/Tooltip'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
  DropdownMenuSub,
  DropdownMenuSubTrigger,
  DropdownMenuSubContent,
  DropdownMenuPortal,
} from "@components/ui/dropdown-menu"
import { signOut } from '@components/Contexts/AuthContext'
import { useTranslation } from 'react-i18next'
import { changeLanguage } from '@/lib/i18n'
import { AVAILABLE_LANGUAGES } from '@/lib/languages'
import { ThemeIconButton, ThemeMenuSub } from '@components/Objects/Theme/ThemeSwitch'
import { AccessibilityIconButton, AccessibilityMenuItem } from '@components/Objects/Accessibility/AccessibilityButton'
import LanguageSwitcher from '@components/Utils/LanguageSwitcher'
import AffiliateMenuItem from '@ee/components/Payments/Affiliates/AffiliateMenuItem'
import CompanyMenuItems from '@ee/components/Companies/CompanyMenuItems'
import GroupMenuItems from '@components/Pages/Groups/GroupMenuItems'
import { useLHAnalytics, AnalyticsEvent } from '@services/analytics'
import { getMenuColorClasses } from '@services/utils/ts/colorUtils'

interface RoleInfo {
  name: string;
  icon: React.ReactNode;
  bgColor: string;
  textColor: string;
  description: string;
}

interface CustomRoleInfo {
  name: string;
  description?: string;
}

export const HeaderProfileBox = ({ primaryColor = '' }: { primaryColor?: string }) => {
  const session = useLHSession() as any
  const { userRoles, rights, canManageOrg } = useAdminStatus()
  const org = useOrg() as any
  const { t, i18n } = useTranslation()
  const { track } = useLHAnalytics()
  const colors = getMenuColorClasses(primaryColor)

  // The user's organizations (deduped) from the session roles, used by the
  // "My Organizations" submenu. Only relevant in multi-org (SaaS) mode, where
  // the apex hub (/home, /new, /billing) exists.
  const multiOrg = isMultiOrgModeEnabled()
  const myOrgs = useMemo(() => {
    const roles = session?.data?.roles || []
    const seen = new Set<number>()
    const orgs: any[] = []
    for (const r of roles) {
      const o = r?.org
      if (o && o.id != null && !seen.has(o.id)) { seen.add(o.id); orgs.push(o) }
    }
    return orgs
  }, [session?.data?.roles])
  // Platform entries (hub, workspace switcher, billing, create) only make sense
  // to people who run an organization. A member who signed up to this school
  // sees the school, not LearnHouse; one who belongs to several schools still
  // gets the switcher.
  const managesAnyOrg = seesPlatformHubFromSession(session)
  // Any second organization, the demo included, is somewhere to switch back from.
  const showOrgSwitcher = managesAnyOrg || myOrgs.length > 1


  const userRoleInfo = useMemo((): RoleInfo | null => {
    if (!userRoles || userRoles.length === 0) return null;

    // Find the highest priority role for the current organization
    const orgRoles = userRoles.filter((role: any) => role.org.id === org?.id);

    if (orgRoles.length === 0) return null;

    // Sort by role priority (admin > maintainer > instructor > user)
    const sortedRoles = [...orgRoles].sort((a: any, b: any) => {
      const getRolePriority = (role: any) => {
        if (role.role.role_uuid === 'role_global_admin' || role.role.id === 1) return 4;
        if (role.role.role_uuid === 'role_global_maintainer' || role.role.id === 2) return 3;
        if (role.role.role_uuid === 'role_global_instructor' || role.role.id === 3) return 2;
        return 1;
      };
      return getRolePriority(b) - getRolePriority(a);
    });

    const highestRole = sortedRoles[0];

    // Define role configurations based on actual database roles
    const roleConfigs: { [key: string]: RoleInfo } = {
      'role_global_admin': {
        name: t('roles.role_admin'),
        icon: <Crown size={12} weight="fill" />,
        bgColor: 'bg-purple-600',
        textColor: 'text-white',
        description: t('roles.role_admin_desc')
      },
      'role_global_maintainer': {
        name: t('roles.role_maintainer'),
        icon: <Shield size={12} weight="fill" />,
        bgColor: 'bg-blue-600',
        textColor: 'text-white',
        description: t('roles.role_maintainer_desc')
      },
      'role_global_instructor': {
        name: t('roles.role_instructor'),
        icon: <Users size={12} weight="fill" />,
        bgColor: 'bg-green-600',
        textColor: 'text-white',
        description: t('roles.role_instructor_desc')
      },
      'role_global_user': {
        name: t('roles.role_user'),
        icon: <User size={12} weight="fill" />,
        bgColor: 'bg-gray-500',
        textColor: 'text-white',
        description: t('roles.role_user_desc')
      }
    };

    // Determine role based on role_uuid or id
    let roleKey = 'role_global_user'; // default
    if (highestRole.role.role_uuid) {
      roleKey = highestRole.role.role_uuid;
    } else if (highestRole.role.id === 1) {
      roleKey = 'role_global_admin';
    } else if (highestRole.role.id === 2) {
      roleKey = 'role_global_maintainer';
    } else if (highestRole.role.id === 3) {
      roleKey = 'role_global_instructor';
    }

    return roleConfigs[roleKey] || roleConfigs['role_global_user'];
    // t is a real dependency: the labels must recompute on language change
  }, [userRoles, org?.id, t]);

  const customRoles = useMemo((): CustomRoleInfo[] => {
    if (!userRoles || userRoles.length === 0) return [];

    // Find roles for the current organization
    const orgRoles = userRoles.filter((role: any) => role.org.id === org?.id);
    
    if (orgRoles.length === 0) return [];

    // Filter for custom roles (not system roles)
    const customRoles = orgRoles.filter((role: any) => {
      // Check if it's a system role
      const isSystemRole = 
        role.role.role_uuid?.startsWith('role_global_') ||
        [1, 2, 3, 4].includes(role.role.id) ||
        ['Admin', 'Maintainer', 'Instructor', 'User'].includes(role.role.name);
      
      return !isSystemRole;
    });

    return customRoles.map((role: any) => ({
      name: role.role.name || t('roles.custom_role'),
      description: role.role.description
    }));
    // t is a real dependency: the fallback label must recompute on language change
  }, [userRoles, org?.id, t]);

  return (
    <div className="flex items-stretch items-center">
      {session.status == 'unauthenticated' && (
        <div className="flex items-stretch grow items-center">
          <ul className="flex space-x-0.5 sm:space-x-1 items-center">
            <li>
              <AccessibilityIconButton className={`h-9 w-9 ${colors.iconBtn}`} />
            </li>
            <li>
              <ThemeIconButton className={`h-9 w-9 ${colors.iconBtn}`} />
            </li>
            <li>
              <LanguageSwitcher primaryColor={primaryColor} />
            </li>
            <li>
              <Link
                className={`px-3 py-2 rounded-lg transition-colors text-sm font-bold ${colors.hoverBg} ${colors.text}`}
                href={getUriWithOrg(org?.slug, '/login')} >{t('auth.login')}</Link>
            </li>
            <li className={`rounded-lg shadow-sm transition-colors px-4 py-2 text-xs sm:text-sm font-bold ms-1 sm:ms-2 ${colors.signUpBtn}`}>
              <Link href={getUriWithOrg(org?.slug, '/signup')}>{t('auth.sign_up')}</Link>
            </li>
          </ul>
        </div>
      )}
      {session.status == 'authenticated' && (
        <div className="flex items-center space-x-0">
          <div className="flex items-center space-x-3">
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <button className={`cursor-pointer flex items-center space-x-3 rounded-lg p-2 transition-colors ${colors.profileHover}`}>
                  <UserAvatar border="border-2" rounded="rounded-lg" width={30} shadow={primaryColor ? '' : undefined} />
                  {/* Name and email only where the header has room for them
                      next to a full menu; the dropdown repeats both. */}
                  <div className="hidden min-[1780px]:flex flex-col items-start space-y-0">
                    <div className="flex items-center space-x-2">
                      <p className={`text-sm font-semibold capitalize ${colors.profileName}`}>{session.data.user.username}</p>
                      {userRoleInfo && userRoleInfo.name !== 'USER' && (
                        <Tooltip 
                          content={userRoleInfo.description}
                          sideOffset={15}
                          side="bottom"
                        >
                          <div className={`text-[6px] ${userRoleInfo.bgColor} ${userRoleInfo.textColor} px-1 py-0.5 font-medium rounded-full flex items-center gap-0.5 w-fit`}>
                            {userRoleInfo.icon}
                            {userRoleInfo.name}
                          </div>
                        </Tooltip>
                      )}
                      {/* Custom roles */}
                      {customRoles.map((customRole, index) => (
                        <Tooltip 
                          key={index}
                          content={customRole.description || `${t('roles.custom_role')}: ${customRole.name}`}
                          sideOffset={15}
                          side="bottom"
                        >
                          <div className="text-[6px] bg-gray-500 text-white px-1 py-0.5 font-medium rounded-full flex items-center gap-0.5 w-fit">
                            <Shield size={12} weight="fill" />
                            {customRole.name}
                          </div>
                        </Tooltip>
                      ))}
                    </div>
                    <p className={`text-xs ${colors.profileMuted}`}>{session.data.user.email}</p>
                  </div>
                  <CaretDown aria-hidden="true" size={16} weight="fill" className={`hidden min-[1780px]:block ${colors.profileMuted}`} />
                </button>
              </DropdownMenuTrigger>
              <DropdownMenuContent className="w-56" align="end">
                <DropdownMenuLabel>
                  <div className="flex items-center space-x-2">
                    <UserAvatar border="border-2" rounded="rounded-full" width={24} />
                    <div>
                      <p className="text-sm font-medium">{session.data.user.username}</p>
                      <p className="text-xs text-gray-500 capitalize">{session.data.user.email}</p>
                    </div>
                  </div>
                </DropdownMenuLabel>
                <DropdownMenuSeparator />
                {rights?.dashboard?.action_access && (
                  <DropdownMenuItem asChild>
                    <Link href="/dash" className="flex items-center space-x-2">
                      <Shield size={16} weight="fill" />
                      <span>{t('common.dashboard')}</span>
                    </Link>
                  </DropdownMenuItem>
                )}
                <DropdownMenuItem asChild>
                  <Link href="/account/general" className="flex items-center space-x-2">
                    <User size={16} weight="fill" />
                    <span>{t('user.user_settings')}</span>
                  </Link>
                </DropdownMenuItem>
                <DropdownMenuItem asChild>
                  <Link href={getUriWithOrg(org?.slug, '/account/purchases')} className="flex items-center space-x-2">
                    <ShoppingBag size={16} weight="fill" />
                    <span>{t('account.purchases')}</span>
                  </Link>
                </DropdownMenuItem>
                <AffiliateMenuItem orgId={org?.id} orgslug={org?.slug} token={session?.data?.tokens?.access_token} />
                <CompanyMenuItems orgId={org?.id} orgslug={org?.slug} token={session?.data?.tokens?.access_token} />
                <GroupMenuItems />
                {multiOrg && showOrgSwitcher && (
                  <>
                    <DropdownMenuSeparator />
                    {managesAnyOrg && (
                      <DropdownMenuItem asChild>
                        <Link href={getMainDomainUri('/home')} className="flex items-center space-x-2">
                          <House size={16} weight="fill" />
                          <span>{t('common.home', { defaultValue: 'Home' })}</span>
                        </Link>
                      </DropdownMenuItem>
                    )}
                    {canManageOrg && (
                      <DropdownMenuItem asChild>
                        <Link href={getMainDomainUri(`/billing?org=${org?.slug ?? ''}`)} className="flex items-center space-x-2">
                          <CreditCard size={16} weight="fill" />
                          <span>{t('common.billing', { defaultValue: 'Billing' })}</span>
                        </Link>
                      </DropdownMenuItem>
                    )}
                    <DropdownMenuSub>
                      <DropdownMenuSubTrigger className="flex items-center gap-2 space-x-2">
                        <Buildings size={16} weight="fill" />
                        <span>{t('common.organizations', { defaultValue: 'Organizations' })}</span>
                      </DropdownMenuSubTrigger>
                      <DropdownMenuPortal>
                        <DropdownMenuSubContent className="max-h-72 overflow-auto">
                          {myOrgs.map((o: any) => (
                            <DropdownMenuItem key={o.id} asChild>
                              <Link href={getUriWithOrg(o.slug, '/')} className="flex items-center space-x-2">
                                <span className="w-5 h-5 rounded bg-white overflow-hidden flex items-center justify-center shrink-0 ring-1 ring-inset ring-black/5">
                                  <OrgSquareLogo
                                    org={o}
                                    alt=""
                                    wideInsetClassName="p-px"
                                    fallback={<span className="w-full h-full bg-gray-100 text-gray-600 text-[10px] font-bold flex items-center justify-center">{(o.name || '?').charAt(0).toUpperCase()}</span>}
                                  />
                                </span>
                                <span className="truncate flex-1">{o.name}</span>
                                {o.id === org?.id && <Check size={14} weight="bold" className="text-green-600 shrink-0" />}
                              </Link>
                            </DropdownMenuItem>
                          ))}
                          {managesAnyOrg && (
                            <>
                              {myOrgs.length > 0 && <DropdownMenuSeparator />}
                              <DropdownMenuItem asChild>
                                <Link href={getMainDomainUri('/new')} className="flex items-center space-x-2 font-semibold">
                                  <Plus size={16} weight="bold" />
                                  <span>{t('common.create_organization', { defaultValue: 'Create organization' })}</span>
                                </Link>
                              </DropdownMenuItem>
                            </>
                          )}
                        </DropdownMenuSubContent>
                      </DropdownMenuPortal>
                    </DropdownMenuSub>
                  </>
                )}
                <DropdownMenuSeparator />
                <ThemeMenuSub />
                <AccessibilityMenuItem />
                <DropdownMenuSub>
                  <DropdownMenuSubTrigger className="flex items-center gap-2 space-x-2">
                    <Globe size={14} weight="fill" />
                    <span>{t('common.language')}</span>
                  </DropdownMenuSubTrigger>
                  <DropdownMenuPortal>
                    <DropdownMenuSubContent>
                      {AVAILABLE_LANGUAGES.map((language) => (
                        <DropdownMenuItem 
                          key={language.code}
                          onClick={() => changeLanguage(language.code)}
                          className="flex items-center justify-between"
                        >
                          <span>{t(language.translationKey)} ({language.nativeName})</span>
                          {i18n.language.split('-')[0] === language.code && <Check size={14} weight="bold" />}
                        </DropdownMenuItem>
                      ))}
                    </DropdownMenuSubContent>
                  </DropdownMenuPortal>
                </DropdownMenuSub>
                <DropdownMenuSeparator />
                <DropdownMenuItem
                  onClick={() => {
                    track(AnalyticsEvent.LogoutClicked, { source: 'header_profile' })
                    signOut({ callbackUrl: '/' })
                  }}
                  className="flex items-center space-x-2 text-red-600 focus:text-red-600"
                >
                  <SignOut size={16} weight="fill" data-dir-flip />
                  <span>{t('common.sign_out')}</span>
                </DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
          </div>
        </div>
      )}
    </div>
  )
}
