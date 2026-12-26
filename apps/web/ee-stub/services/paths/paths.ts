// OSS stub: learning paths require Enterprise Edition.
export interface Path {
  path_uuid: string
  name: string
  description?: string
  public: boolean
  published: boolean
  seo?: any
  courses?: { course_uuid: string; completed: boolean; locked: boolean; course: any }[]
  [key: string]: any
}

export async function getOrgPaths(_orgId: number, _token?: string, _next?: any): Promise<Path[]> {
  return []
}

export async function getPath(_pathUuid: string, _token?: string, _next?: any): Promise<Path | null> {
  return null
}
