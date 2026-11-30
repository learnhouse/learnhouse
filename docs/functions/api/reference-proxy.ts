// Same-origin proxy for the API Reference playground, as a Cloudflare Pages
// Function (was app/api/reference-proxy under Next.js; the handler and its
// checks are unchanged).
import { POST } from '../../app/api/reference-proxy/route.js';

export const onRequestPost: PagesFunction = ({ request }) => POST(request);
