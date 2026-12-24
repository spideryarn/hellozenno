import { PUBLIC_SUPABASE_URL, PUBLIC_SUPABASE_ANON_KEY } from '$app/env/public'
import { createServerClient } from '@supabase/ssr'
import type { Handle } from '@sveltejs/kit/hooks'
import type { Database } from '$lib/database.types'

export const handle: Handle = async ({ event, resolve }) => {
  let cacheHeadersSet = false

  event.locals.supabase = createServerClient<Database>(PUBLIC_SUPABASE_URL, PUBLIC_SUPABASE_ANON_KEY, {
    cookies: {
      getAll: () => event.cookies.getAll(),
      // headers: Cache-Control and friends, so that no shared cache keeps a response carrying cookies
      setAll: (cookiesToSet, headers) => {
        // Once only: setHeaders throws on a repeat, and one request can refresh and then sign out
        if (!cacheHeadersSet && Object.keys(headers).length > 0) {
          event.setHeaders(headers)
          cacheHeadersSet = true
        }
        cookiesToSet.forEach(({ name, value, options }) => {
          event.cookies.set(name, value, { ...options, path: '/' })
        })
      },
    },
  })

  event.locals.safeGetSession = async () => {
    const {
      data: { session },
    } = await event.locals.supabase.auth.getSession()
    if (!session) {
      return { session: null, user: null }
    }

    const {
      data: { user },
      error,
    } = await event.locals.supabase.auth.getUser()
    if (error) {
      // The client would go on sending the token it read from the cookie, so give the rest of this
      // request one that is signed out
      event.locals.supabase = createServerClient<Database>(PUBLIC_SUPABASE_URL, PUBLIC_SUPABASE_ANON_KEY, {
        cookies: { getAll: () => [], setAll: () => {} },
      })
      return { session: null, user: null }
    }

    return { session, user }
  }

  const { session, user } = await event.locals.safeGetSession()
  event.locals.session = session
  event.locals.user = user

  return resolve(event, {
    filterSerializedResponseHeaders(name) {
      return name === 'content-range' || name === 'x-supabase-api-version'
    },
  })
} 