import { describe, expect, it } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/svelte';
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

	it('shows markup as text unless the column says it is HTML', () => {
		render(DataGrid, { columns, rows: rows.slice(0, 1) });
		expect(screen.getByText('<b>x</b>')).toBeInTheDocument();
	});

	it('loads its rows from an async provider', async () => {
		render(DataGrid, { columns, loadData: async () => ({ rows, total: 2 }) });
		await waitFor(() => expect(screen.getByText('δύο')).toBeInTheDocument());
	});
});
