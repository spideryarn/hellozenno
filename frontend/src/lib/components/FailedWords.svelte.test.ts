import { expect, test } from 'vitest';
import { render } from '@testing-library/svelte';
import FailedWords from './FailedWords.svelte';

test('names each failed word and why, as plain text', () => {
  const { container } = render(FailedWords, {
    props: {
      failedWords: [{ word: 'λιμάνι', reason: 'The AI service is <b>busy</b>.' }],
      untriedWords: 4
    }
  });
  expect(container.textContent).toContain('λιμάνι: The AI service is <b>busy</b>.');
  expect(container.textContent).toContain('Words not tried yet: 4.');
});

test('shows nothing when no word failed', () => {
  const { container } = render(FailedWords, { props: { failedWords: [] } });
  expect(container.textContent?.trim()).toBe('');
});
