import type { APITokenCreateRequest, APITokenRights } from '@services/api_tokens/api_tokens'
import { fromLocalInput } from '../../../../../lib/drip'

/** What the create form sends. `expiry` is a `datetime-local` value in the
 *  admin's own time, so it goes out as an exact moment (UTC). */
export function tokenRequest(form: {
  name: string
  description: string
  expiry: string
  rights: APITokenRights
}): APITokenCreateRequest {
  return {
    name: form.name.trim(),
    description: form.description.trim() || null,
    rights: form.rights,
    expires_at: fromLocalInput(form.expiry),
  }
}
