import { describe, expect, it } from 'vitest';
import { canChange } from './user-utils';

const viewer = (is_admin: boolean | null) => ({ user: { id: 'me' }, is_admin });

describe('canChange', () => {
  it('is for the person who added the item, and admins', () => {
    expect(canChange('me', viewer(false))).toBe(true);
    expect(canChange('someone-else', viewer(false))).toBe(false);
    expect(canChange('someone-else', viewer(true))).toBe(true);
  });

  it('is only for admins if nobody is recorded', () => {
    expect(canChange(null, viewer(false))).toBe(false);
    expect(canChange(undefined, viewer(null))).toBe(false);
    expect(canChange(null, viewer(true))).toBe(true);
  });

  it('is never for a signed-out reader', () => {
    expect(canChange(null, { user: null, is_admin: null })).toBe(false);
    expect(canChange(undefined, {})).toBe(false);
  });
});
