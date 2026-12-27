export const queryKeys = {
  org: {
    detail: (slug: string) => ['org', slug] as const,
    users: (orgId: number) => ['org', orgId, 'users'] as const,
    usage: (orgId: number) => ['org', orgId, 'usage'] as const,
    admins: (orgId: number) => ['org', orgId, 'admins'] as const,
    inviteCodes: (orgId: number) => ['org', orgId, 'inviteCodes'] as const,
    roles: (orgId: number) => ['org', orgId, 'roles'] as const,
    auditLogs: (orgId: number) => ['org', orgId, 'auditLogs'] as const,
    reports: (orgId: number) => ['org', orgId, 'reports'] as const,
    automations: (orgId: number) => ['org', orgId, 'automations'] as const,
    apiTokens: (orgId: number) => ['org', orgId, 'apiTokens'] as const,
  },
  courses: {
    list: (orgSlug: string) => ['courses', orgSlug] as const,
    // The learner catalog in a content language (and optional language filter).
    // Under the list prefix, so invalidating `list` refreshes it too.
    catalog: (orgSlug: string, lang?: string, language?: string) =>
      lang || language ? (['courses', orgSlug, { lang: lang || '', language: language || '' }] as const) : (['courses', orgSlug] as const),
    // The courses the dashboard lists for this person, drafts included: all of
    // them for whoever manages every course, their own for an instructor. Kept
    // under the list prefix so invalidating `list` refreshes it too.
    dashAll: (orgSlug: string) => ['courses', orgSlug, 'dash-all'] as const,
    // Every course the person can open, drafts included, for pickers (enroll a
    // member, link a group) that are not limited to what they author.
    pickable: (orgSlug: string) => ['courses', orgSlug, 'pickable'] as const,
    detail: (uuid: string) => ['course', uuid] as const,
    // `lang` = the learner's content language list: each language version is
    // its own entry, still under the meta prefix that save actions invalidate.
    meta: (uuid: string, lang?: string) => (lang ? (['course', uuid, 'meta', { lang }] as const) : (['course', uuid, 'meta'] as const)),
    contributors: (uuid: string) => ['course', uuid, 'contributors'] as const,
    updates: (uuid: string) => ['course', uuid, 'updates'] as const,
    rights: (uuid: string) => ['course', uuid, 'rights'] as const,
  },
  activity: {
    detail: (uuid: string, lang?: string) => (lang ? (['activity', uuid, { lang }] as const) : (['activity', uuid] as const)),
    editorBootstrap: (uuid: string) => ['activity', uuid, 'editor-bootstrap'] as const,
    versions: (uuid: string) => ['activity', uuid, 'versions'] as const,
    state: (uuid: string) => ['activity', uuid, 'state'] as const,
  },
  trail: {
    org: (orgId: number) => ['trail', 'org', orgId] as const,
  },
  folders: {
    list: (orgId: number) => ['folders', orgId] as const,
    detail: (uuid: string) => ['folder', uuid] as const,
  },
  media: {
    list: (orgId: number) => ['media', orgId] as const,
    detail: (uuid: string) => ['media', uuid] as const,
  },
  community: {
    list: (orgId: number, page?: number) => ['communities', orgId, page] as const,
    detail: (uuid: string) => ['community', uuid] as const,
    rights: (uuid: string) => ['community', uuid, 'rights'] as const,
    discussions: (uuid: string, sort: string, page: number) => ['community', uuid, 'discussions', sort, page] as const,
    byCourse: (courseUuid: string) => ['community', 'byCourse', courseUuid] as const,
  },
  discussion: {
    detail: (uuid: string) => ['discussion', uuid] as const,
    comments: (uuid: string, page: number) => ['discussion', uuid, 'comments', page] as const,
    reactions: (uuid: string) => ['discussion', uuid, 'reactions'] as const,
  },
  assignments: {
    list: (orgSlug: string) => ['assignments', orgSlug] as const,
    // The signed-in learner's assignments across their courses (Progress page).
    mine: (orgId: number) => ['assignments', 'me', orgId] as const,
    detail: (uuid: string, lang?: string) => (lang ? (['assignment', uuid, { lang }] as const) : (['assignment', uuid] as const)),
    tasks: (uuid: string, lang?: string) => (lang ? (['assignment', uuid, 'tasks', { lang }] as const) : (['assignment', uuid, 'tasks'] as const)),
    submission: (uuid: string) => ['assignment', uuid, 'submission', 'me'] as const,
    taskSubmission: (uuid: string) => ['assignment', uuid, 'task-submission', 'me'] as const,
    analytics: (uuid: string) => ['assignment', uuid, 'analytics'] as const,
    allSubmissions: (uuid: string) => ['assignment', uuid, 'submissions'] as const,
    // One course's assignments for the dashboard list. Under the
    // 'assignments-all' prefix, which every assignment mutation invalidates.
    byCourse: (courseUuid: string) => ['assignments-all', 'course', courseUuid] as const,
  },
  // Peer review on an assignment. Everything sits under ['peer-review', uuid]
  // so invalidating `all(uuid)` refreshes the learner and instructor views.
  peerReview: {
    all: (assignmentUuid: string) => ['peer-review', assignmentUuid] as const,
    settings: (assignmentUuid: string) => ['peer-review', assignmentUuid, 'settings'] as const,
    me: (assignmentUuid: string) => ['peer-review', assignmentUuid, 'me'] as const,
    calibration: (assignmentUuid: string) => ['peer-review', assignmentUuid, 'calibration'] as const,
    review: (reviewUuid: string) => ['peer-review', 'review', reviewUuid] as const,
    overview: (assignmentUuid: string) => ['peer-review', assignmentUuid, 'overview'] as const,
    submission: (assignmentUuid: string, userId: number | string) => ['peer-review', assignmentUuid, 'submission', String(userId)] as const,
  },
  editorTemplates: {
    list: (orgId: number) => ['editor-templates', orgId] as const,
  },
  dynamicOptions: {
    detail: (activityUuid: string) => ['dynamic-options', activityUuid] as const,
  },
  editorVariables: {
    list: (orgId: number) => ['editor-variables', orgId] as const,
  },
  usergroups: {
    list: (orgId: number) => ['usergroups', orgId] as const,
    resources: (ugId: string, orgId: number) => ['usergroup', ugId, 'resources', orgId] as const,
    members: (ugId: string) => ['usergroup', ugId, 'members'] as const,
  },
  playgrounds: {
    list: (orgSlug: string | number) => ['playgrounds', orgSlug] as const,
    detail: (uuid: string) => ['playground', uuid] as const,
  },
  boards: {
    list: (orgSlug: string | number) => ['boards', orgSlug] as const,
    detail: (uuid: string) => ['board', uuid] as const,
    members: (uuid: string) => ['board', uuid, 'members'] as const,
  },
  podcasts: {
    list: (orgSlug: string) => ['podcasts', orgSlug] as const,
    // The podcasts the dashboard lists for this person, drafts included.
    dashList: (orgSlug: string) => ['podcasts', orgSlug, 'dash'] as const,
    detail: (uuid: string) => ['podcast', uuid] as const,
    meta: (uuid: string) => ['podcast', uuid, 'meta'] as const,
    episodes: (uuid: string) => ['podcast', uuid, 'episodes'] as const,
  },
  paths: {
    list: (orgId: number) => ['paths', orgId] as const,
    detail: (uuid: string) => ['path', uuid] as const,
    learners: (uuid: string) => ['path', uuid, 'learners'] as const,
    mine: (orgId: number) => ['paths', orgId, 'mine'] as const,
    forCourse: (courseUuid: string) => ['paths', 'course', courseUuid] as const,
    certificate: (uuid: string) => ['pathCertificate', uuid] as const,
    myCertificates: () => ['pathCertificates', 'mine'] as const,
  },
  calendar: {
    all: ['calendar'] as const,
    events: (orgId: number, start: string, end: string) => ['calendar', orgId, start, end] as const,
  },
  liveSessions: {
    list: (orgId: number, scope: string, extra?: string) => ['liveSessions', orgId, scope, extra ?? ''] as const,
    all: ['liveSessions'] as const,
    detail: (uuid: string) => ['liveSession', uuid] as const,
    now: (orgId: number) => ['liveSessions', orgId, 'now'] as const,
    recordings: (uuid: string) => ['liveSession', uuid, 'recordings'] as const,
    attendance: (uuid: string) => ['liveSession', uuid, 'attendance'] as const,
    polls: (uuid: string) => ['liveSession', uuid, 'polls'] as const,
    settings: (orgId: number) => ['liveSessions', orgId, 'settings'] as const,
    activity: (activityUuid: string) => ['liveSession', 'activity', activityUuid] as const,
  },
  ai: {
  },
  certifications: {
    detail: (uuid: string) => ['certification', uuid] as const,
    byCourse: (courseUuid: string) => ['certification', 'byCourse', courseUuid] as const,
  },
  analytics: {
    pipe: (orgId: number, pipeName: string, params: string) => ['analytics', orgId, 'pipe', pipeName, params] as const,
    detail: (orgId: number, queryName: string, params: string) => ['analytics', orgId, 'detail', queryName, params] as const,
    db: (orgId: number, queryName: string, params: string) => ['analytics', orgId, 'db', queryName, params] as const,
    planInfo: (orgId: number) => ['analytics', orgId, 'planInfo'] as const,
    coursePipe: (orgId: number, courseUuid: string, pipeName: string, params: string) => ['analytics', orgId, 'course', courseUuid, 'pipe', pipeName, params] as const,
    courseDetail: (orgId: number, courseUuid: string, queryName: string, params: string) => ['analytics', orgId, 'course', courseUuid, 'detail', queryName, params] as const,
  },
  audit: {
    user: (orgId: number, userId: number, days: number) => ['audit', orgId, 'user', userId, days] as const,
    summary: (orgId: number, userIds: string, days: number) => ['audit', orgId, 'summary', userIds, days] as const,
  },
  courseUsergroups: {
    resources: (courseUuid: string, orgId: number) => ['courseUsergroups', courseUuid, orgId] as const,
  },
  instance: {
    license: () => ['instance', 'license'] as const,
  },
  backoffice: {
    status: () => ['backoffice', 'status'] as const,
    orgs: () => ['backoffice', 'orgs'] as const,
    users: () => ['backoffice', 'users'] as const,
    analytics: () => ['backoffice', 'analytics'] as const,
    apiTokens: () => ['backoffice', 'apiTokens'] as const,
  },
  payments: {
    configs: (orgId: number) => ['payments', orgId, 'configs'] as const,
    offers: (orgId: number) => ['payments', orgId, 'offers'] as const,
    customers: (orgId: number) => ['payments', orgId, 'customers'] as const,
    groups: (orgId: number) => ['payments', orgId, 'groups'] as const,
    stats: (orgId: number) => ['payments', orgId, 'stats'] as const,
    sellable: (orgId: number) => ['payments', orgId, 'sellable'] as const,
    included: (orgId: number, offerId: number) => ['payments', orgId, 'included', offerId] as const,
    access: (orgId: number, filters: object) => ['payments', orgId, 'access', filters] as const,
    promotionCodes: (orgId: number) => ['payments', orgId, 'promotionCodes'] as const,
    paywall: (orgId: number, resourceUuid: string) => ['payments', orgId, 'paywall', resourceUuid] as const,
    offerUserGroups: (orgId: number, offerId: number) => ['payments', orgId, 'offerUserGroups', offerId] as const,
    courseAccess: (orgId: number, courseUuid: string) => ['payments', orgId, 'courseAccess', courseUuid] as const,
    myCourseAccess: (orgId: number, courseUuid: string) => ['payments', orgId, 'myCourseAccess', courseUuid] as const,
  },
}
