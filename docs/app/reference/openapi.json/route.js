import { getSpec } from '../../../lib/reference/fetch-spec'


// The OpenAPI document the reference is built from. The API only serves its
// own copy in development, so the docs publish this one.
export async function GET() {
  return Response.json(await getSpec(), { headers: { 'Cache-Control': 'public, max-age=0, s-maxage=3600' } })
}
