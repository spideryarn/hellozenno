import type { LayoutServerLoad } from './$types';
import { error, redirect } from '@sveltejs/kit';
import { API_BASE_URL } from '$lib/config';

/** Asks the backend. Null means that it gave no clear answer. */
async function isAdmin(accessToken: string): Promise<boolean | null> {
  try {
    const resp = await fetch(`${API_BASE_URL}/api/admin/whoami`, {
      headers: { Authorization: `Bearer ${accessToken}` }
    });
    if (resp.status === 403) return false;
    const answer = resp.ok ? (await resp.json())?.is_admin : null;
    if (typeof answer === 'boolean') return answer;
    console.error('Admin check gave no clear answer, status', resp.status);
  } catch (e) {
    console.error('Admin check failed:', e);
  }
  return null;
}

export const load: LayoutServerLoad = async ({ url, locals: { session, user } }) => {
  void url.pathname; // Reading it makes SvelteKit run this check again on each admin page

  if (!session || !user) redirect(307, '/auth?next=/admin');

  // Not a redirect to login: that page sends a signed-in reader straight back here
  const admin = await isAdmin(session.access_token);
  if (admin === null) error(503, 'Could not check whether you are an admin. Please try again.');
  if (!admin) error(403, 'This page is for admins only');

  return {};
};
