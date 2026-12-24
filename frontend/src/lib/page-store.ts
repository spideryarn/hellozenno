import { page as state } from '$app/state';
import { toStore, type Readable } from 'svelte/store';

type Page = Pick<typeof state, 'url' | 'params' | 'route' | 'status' | 'error' | 'data' | 'form'>;

const snapshot = (): Page => ({
	url: state.url,
	params: state.params,
	route: state.route,
	status: state.status,
	error: state.error,
	data: state.data,
	form: state.form
});

/**
 * `$app/state`'s page as a store, for components that still use `export let` and `$:`.
 *
 * SvelteKit 3 removed `$app/stores`. Its replacement cannot simply be swapped in there: a `$:`
 * statement does not re-run when a property of `$app/state`'s page changes, so it would keep the
 * values of the first page after a client-side navigation. Components in runes mode should import
 * `page` from `$app/state` instead.
 *
 * The store is made on subscription, not once, because on the server the page belongs to a request.
 */
export const page: Readable<Page> = {
	subscribe: (run, invalidate) => toStore(snapshot).subscribe(run, invalidate)
};
