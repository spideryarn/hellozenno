/**
 * Why a file wasn't uploaded, in words for the reader, or null if it was.
 * Expects the answer to an upload of this one file.
 */
export function uploadProblem(
	fileName: string,
	status: number,
	body: { error?: string; skipped_count?: number }
): string | null {
	// Vercel refuses anything over 4.5MB before it reaches us, so there is no message from our API
	if (status === 413) return `${fileName} is too big`;
	if (status === 401) return `Please log in to upload ${fileName}`;
	if (status === 400 && body.error) return body.error;
	if (status < 200 || status >= 300) return `${fileName} couldn't be uploaded`;
	if (body.skipped_count) return `There is already a file called ${fileName} in this folder`;
	return null;
}
