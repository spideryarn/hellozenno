import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { supabaseDataProvider } from '$lib/datagrid/providers/supabase';
import DataGrid from './DataGrid.svelte';

const columns = [
	{ id: 'id', header: 'ID', width: 60 },
	{ id: 'word', header: 'Word' },
	{ id: 'markup', header: 'Markup', accessor: () => '<b>x</b>' }
];
const rows = [
	{ id: 1, word: 'ένα' },
	{ id: 2, word: 'δύο' }
];

describe('DataGrid', () => {
	it('shows a header and a plain row per item', () => {
		render(DataGrid, { columns, rows });

		expect(screen.getAllByRole('columnheader').map((h) => h.textContent?.trim())).toEqual([
			'ID',
			'Word',
			'Markup'
		]);
		expect(screen.getAllByRole('row')).toHaveLength(3);
		expect(screen.queryByRole('link')).toBeNull();
	});

	it('links every cell of a row when given getRowUrl', () => {
		render(DataGrid, { columns, rows, getRowUrl: (row: { id: number }) => `/items/${row.id}` });

		const links = within(screen.getAllByRole('row')[2]!).getAllByRole('link');
		expect(links.map((a) => a.getAttribute('href'))).toEqual(['/items/2', '/items/2', '/items/2']);
	});

	it('shows markup as text', () => {
		render(DataGrid, { columns, rows: rows.slice(0, 1) });
		expect(screen.getByText('<b>x</b>')).toBeInTheDocument();
	});

	it('loads its rows from an async provider', async () => {
		render(DataGrid, { columns, loadData: async () => ({ rows, total: 2 }) });
		await waitFor(() => expect(screen.getByText('δύο')).toBeInTheDocument());
	});

	it('keeps the rows from the server until the reader sorts, then shows only the newest order', async () => {
		const answers: ((word: string) => void)[] = [];
		const loadData = vi.fn(
			() =>
				new Promise<{ rows: object[]; total: number }>((resolve) =>
					answers.push((word) => resolve({ rows: [{ id: 1, word }], total: 150 }))
				)
		);
		render(DataGrid, { columns, loadData, initialRows: rows, initialTotal: 150 });
		await new Promise((resolve) => setTimeout(resolve));
		expect(loadData).not.toHaveBeenCalled();
		expect(screen.getByText('δύο')).toBeInTheDocument();

		await fireEvent.click(screen.getByRole('columnheader', { name: /Word/ }));
		await fireEvent.click(screen.getByRole('columnheader', { name: /Word/ }));
		expect(loadData).toHaveBeenCalledTimes(2);
		answers[1]!('new');
		await waitFor(() => expect(screen.getByText('new')).toBeInTheDocument());
		answers[0]!('old');
		await new Promise((resolve) => setTimeout(resolve));
		expect(screen.queryByText('old')).toBeNull();
	});

	it('moves to the next page, of its own rows or from the provider', async () => {
		const { unmount } = render(DataGrid, { columns, rows, pageSize: 1 });
		await fireEvent.click(screen.getAllByTitle('Next Page')[0]!);
		expect(screen.getByText('δύο')).toBeInTheDocument();
		expect(screen.queryByText('ένα')).toBeNull();
		unmount();

		const loadData = vi.fn(async () => ({ rows: rows.slice(1), total: 2 }));
		const first = { initialRows: rows.slice(0, 1), initialTotal: 2 };
		render(DataGrid, { columns, loadData, pageSize: 1, ...first });
		await fireEvent.click(screen.getAllByTitle('Next Page')[0]!);
		expect(await screen.findByText('δύο')).toBeInTheDocument();
		expect(loadData.mock.calls).toEqual([[expect.objectContaining({ page: 2, pageSize: 1 })]]);
	});

	it("says when it couldn't load, rather than that there is no data", async () => {
		vi.spyOn(console, 'error').mockImplementation(() => {});
		const failing = { from: () => ({ select: () => query }) };
		const query = {
			order: () => query,
			range: async () => ({ data: null, count: null, error: new Error('timeout') })
		};
		const loadData = supabaseDataProvider({ table: 'lemma', client: failing as never });
		render(DataGrid, { columns, loadData });
		expect(await screen.findByRole('alert')).toHaveTextContent("Couldn't load");
		expect(screen.queryByText('No data')).toBeNull();
	});
});
