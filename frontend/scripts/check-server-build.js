/**
 * Loads every page of the production build, as Vercel would. Run it after `npm run build`:
 *
 *   node --no-experimental-require-module scripts/check-server-build.js
 *
 * Vercel refuses require() of an ES module, which Node allows by default. So a CommonJS package that
 * does this works everywhere else, and gives a 500 on Vercel.
 */
import { readdir } from 'node:fs/promises';

if (process.features.require_module) {
	console.error('Run this with: node --no-experimental-require-module');
	process.exit(1);
}

const nodes = new URL('../.svelte-kit/output/server/nodes/', import.meta.url);
const files = (await readdir(nodes)).filter((file) => file.endsWith('.js'));
let failed = files.length === 0;
for (const file of files) {
	try {
		const node = await import(new URL(file, nodes).href);
		await node.component?.();
	} catch (error) {
		failed = true;
		console.error(`FAILED  ${file}:`, error);
	}
}
console.log(`${files.length} pages and layouts ${failed ? 'checked: FAILED' : 'load'}`);
process.exit(failed ? 1 : 0);
