import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/svelte';
import SourcedirHeader from './SourcedirHeader.svelte';

const props = {
  sourcedir: { id: 1, path: 'My folder', slug: 'my-folder', target_language_code: 'el', description: null },
  target_language_code: 'el',
  sourcedir_slug: 'my-folder',
  supported_languages: [{ code: 'el', name: 'Greek' }],
};

async function open(canEdit: boolean) {
  render(SourcedirHeader, { props: { ...props, canEdit } });
  await fireEvent.click(screen.getByText(/Expand/));
  // The description is there for everybody, so the header is open
  expect(screen.getByText('Description')).toBeTruthy();
}

describe('SourcedirHeader', () => {
  beforeEach(() => {
    // jsdom has no animations, and opening the header slides
    Element.prototype.animate = vi.fn(() => ({ cancel() {} }) as unknown as Animation);
  });
  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });

  it('hides rename, delete and language from people who may not change the folder', async () => {
    await open(false);
    expect(screen.queryByText('Rename')).toBeNull();
    expect(screen.queryByText('Delete')).toBeNull();
    expect(screen.queryByTitle('Change directory language')).toBeNull();
  });

  it('offers them to people who may, and says the folder has to be empty', async () => {
    const confirm = vi.fn(() => false);
    vi.stubGlobal('confirm', confirm);
    await open(true);
    expect(screen.getByText('Rename')).toBeTruthy();
    expect(screen.getByTitle('Change directory language')).toBeTruthy();
    await fireEvent.click(screen.getByText('Delete'));
    expect(confirm).toHaveBeenCalledWith(expect.stringContaining('It has to be empty'));
  });
});
