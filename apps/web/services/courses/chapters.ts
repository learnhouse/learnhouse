import type { outlineOrder } from '@/lib/courseOutline'
import { getAPIUrl } from '@services/config/config'
import {
  RequestBodyWithAuthHeader,
  errorHandling,
} from '@services/utils/ts/requests'

/*
 This file includes only POST, PUT, DELETE requests
 GET requests are called from the frontend using SWR (https://swr.vercel.app/)
*/

//TODO : depreciate this function
export async function getCourseChaptersMetadata(
  course_uuid: any,
  next: any,
  access_token: any
) {
  const result = await fetch(
    `${getAPIUrl()}chapters/meta/course_${course_uuid}`,
    RequestBodyWithAuthHeader('GET', null, next, access_token)
  )
  const res = await errorHandling(result)
  return res
}

export async function updateChaptersMetadata(
  course_uuid: any,
  data: any,
  access_token: any
) {
  const result: any = await fetch(
    `${getAPIUrl()}chapters/course/course_${course_uuid}/order`,
    RequestBodyWithAuthHeader('PUT', data, null, access_token)
  )
  const res = await errorHandling(result)
  return res
}

export async function updateChapter(
  coursechapter_id: any,
  data: any,
  access_token: any
) {
  const result: any = await fetch(
    `${getAPIUrl()}chapters/${coursechapter_id}`,
    RequestBodyWithAuthHeader('PUT', data, null, access_token)
  )
  const res = await errorHandling(result)
  return res
}

export async function updateCourseOrderStructure(
  course_uuid: any,
  data: ReturnType<typeof outlineOrder>,
  access_token: any
) {
  const result: any = await fetch(
    `${getAPIUrl()}chapters/course/${course_uuid}/order`,
    RequestBodyWithAuthHeader('PUT', data, null, access_token)
  )
  const res = await errorHandling(result)
  return res
}

export async function createChapter(data: any, access_token: any) {
  const result: any = await fetch(
    `${getAPIUrl()}chapters/`,
    RequestBodyWithAuthHeader('POST', data, null, access_token)
  )
  const res = await errorHandling(result)

  return res
}

/** With `holding`, the activities on screen, the API refuses (409) when the chapter has another one. */
export async function deleteChapter(coursechapter_id: any, access_token: any, holding?: number[]) {
  const result: any = await fetch(
    `${getAPIUrl()}chapters/${coursechapter_id}${holding ? `?holding=${holding.join(',')}` : ''}`,
    RequestBodyWithAuthHeader('DELETE', null, null, access_token)
  )
  try {
    return await errorHandling(result)
  } catch (error) {
    // A stale editor can still show a chapter another editor already removed.
    if (
      error instanceof Error && 'status' in error && error.status === 404 &&
      error.message === 'Chapter does not exist'
    ) {
      return
    }
    throw error
  }
}

export async function getChapterUserGroups(
  chapter_uuid: string,
  access_token: string
) {
  const result: any = await fetch(
    `${getAPIUrl()}chapters/${chapter_uuid}/usergroups`,
    RequestBodyWithAuthHeader('GET', null, null, access_token)
  )
  return errorHandling(result)
}

export async function addUserGroupToChapter(
  chapter_uuid: string,
  usergroup_uuid: string,
  access_token: string
) {
  const result: any = await fetch(
    `${getAPIUrl()}chapters/${chapter_uuid}/usergroups/${usergroup_uuid}`,
    RequestBodyWithAuthHeader('POST', null, null, access_token)
  )
  return errorHandling(result)
}

export async function removeUserGroupFromChapter(
  chapter_uuid: string,
  usergroup_uuid: string,
  access_token: string
) {
  const result: any = await fetch(
    `${getAPIUrl()}chapters/${chapter_uuid}/usergroups/${usergroup_uuid}`,
    RequestBodyWithAuthHeader('DELETE', null, null, access_token)
  )
  return errorHandling(result)
}
