import { expect, test } from 'vitest';
import { uploadProblem } from '../upload-problem';

test.each([
	['uploaded', 200, { uploaded_count: 1, skipped_count: 0 }, null],
	['already there', 200, { uploaded_count: 0, skipped_count: 1 }, /already a file called a\.jpg/],
	['refused by our API', 400, { error: "We can't read a.jpg" }, /^We can't read a\.jpg$/],
	['refused by Vercel, with no JSON', 413, {}, /^a\.jpg is too big$/],
	['logged out', 401, { error: 'Unauthorized' }, /log in to upload a\.jpg/],
	['failed on our side', 500, { error: 'Internal detail' }, /^a\.jpg couldn't be uploaded$/]
])('%s', (_, status, body, expected) => {
	const problem = uploadProblem('a.jpg', status, body);
	if (expected) expect(problem).toMatch(expected);
	else expect(problem).toBeNull();
});
