/**
 * Tries the server part of the production build, as Vercel would run it. `npm run build` ends with
 * this, on Vercel too, so a build that can't open its pages never goes live. To run only this:
 *
 *   node --no-experimental-require-module check-server-build.js
 *
 * Vercel refuses require() of an ES module, which Node allows by default. So a CommonJS package that
 * does this works everywhere else, and gives a 500 on Vercel. It uses a copy of the function that
 * Vercel gets, away from node_modules, so a package that was left out shows up. It contacts nothing.
 */
import { rmSync } from 'node:fs';
import { cp, mkdtemp, readdir } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

if (process.features.require_module) {
	console.error('Run this with: node --no-experimental-require-module');
	process.exit(1);
}

const copy = await mkdtemp(join(tmpdir(), 'server-build-'));
process.on('exit', () => rmSync(copy, { recursive: true, force: true }));
const built = fileURLToPath(new URL('.vercel/output/functions/', import.meta.url));
await cp(join(built, '![-]/catchall.func'), copy, { recursive: true });
const app = pathToFileURL(join(copy, '.svelte-kit/'));
let failures = 0;

async function check(name, run) {
	try {
		await run();
		console.log(`ok      ${name}`);
	} catch (error) {
		failures++;
		console.error(`FAILED  ${name}:`, error);
	}
}

await check('Every page and layout loads', async () => {
	const nodes = new URL('output/server/nodes/', app);
	const files = (await readdir(nodes)).filter((file) => file.endsWith('.js'));
	const results = await Promise.allSettled(
		files.map(async (file) => (await import(new URL(file, nodes).href)).component?.())
	);
	const errors = results.flatMap((result, i) =>
		result.status === 'rejected' ? [`${files[i]}: ${result.reason}`] : []
	);
	if (!files.length || errors.length) throw new Error(errors.join('\n') || 'there are none');
});

// What the API would answer
const linked =
	'<p><a href="/language/el/wordform/%CE%BD%CE%B1%CE%B9" class="word-link">Ναι</a>.</p>';
const word = { word: 'Ναι', lemma: 'ναι', start: 0, end: 3, translations: ['yes'] };
const answers = {
	'/api/lang/sourcefile/el/folder/file/text': {
		sourcedir: { path: 'Folder', slug: 'folder', target_language_code: 'el' },
		sourcefile: {
			filename: 'file.txt',
			slug: 'file',
			sourcefile_type: 'text',
			text_target: 'Ναι.'
		},
		text_data: { text: 'Ναι.', recognized_words: [word] },
		recognized_words: [word],
		enhanced_text: linked,
		available_sourcedirs: [],
		metadata: {},
		navigation: {},
		wordforms: [],
		stats: {}
	},
	'/api/lang/sourcefile/el/folder/file/status': { status: {} },
	'/api/lang/sentence/el/nai': {
		sentence: {
			id: 1,
			slug: 'nai',
			target_language_code: 'el',
			sentence: 'Ναι.',
			translation: 'Yes.'
		},
		enhanced_sentence_text: linked,
		metadata: {}
	}
};
globalThis.fetch = async (request) => {
	const { pathname } = new URL(request.url ?? request);
	if (!(pathname in answers)) throw new Error(`the page asked for ${pathname}`);
	return Response.json(answers[pathname]);
};

const { default: server } = await import(new URL('vercel-tmp/index.js', app).href);
for (const path of ['/language/el/source/folder/file/text', '/language/el/sentence/nai']) {
	await check(`${path} opens, with a word to click on`, async () => {
		const response = await server.fetch(new Request(`https://www.hellozenno.com${path}`));
		const page = await response.text();
		if (response.status !== 200) throw new Error(`status ${response.status}`);
		if (!/class="[^"]*word-link/.test(page)) throw new Error('there is no word to click on');
	});
}

process.exit(failures ? 1 : 0);
