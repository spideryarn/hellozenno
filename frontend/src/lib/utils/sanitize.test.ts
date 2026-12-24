// @vitest-environment jsdom
import { describe, it, expect } from 'vitest';
import { sanitizeHtml, escapeHtml } from './sanitize';

describe('sanitizeHtml', () => {
	describe('XSS payload neutralization', () => {
		const XSS_PAYLOADS = [
			'<script>alert(1)</script>',
			'<script src="evil.js"></script>',
			'<img src=x onerror=alert(1)>',
			'<img src="x" onerror="alert(1)">',
			'<a href="javascript:alert(1)">click</a>',
			'<a href="JAVASCRIPT:alert(1)">click</a>',
			'<a href=" javascript:alert(1)">click</a>',
			'<a href="data:text/html,<script>alert(1)</script>">click</a>',
			'<a href="vbscript:alert(1)">click</a>',
			'<svg onload=alert(1)>',
			'<svg/onload=alert(1)>',
			'<div style="background:url(javascript:alert(1))">',
			'<div onclick="alert(1)">click me</div>',
			'<body onload="alert(1)">',
			'<input onfocus="alert(1)" autofocus>',
			'<marquee onstart="alert(1)">',
			'<iframe src="javascript:alert(1)">',
			'<object data="javascript:alert(1)">',
			'<embed src="javascript:alert(1)">',
			'"><script>alert(1)</script>',
			"'><script>alert(1)</script>",
			'<math><mtext><table><mglyph><style><img src=x onerror=alert(1)>'
		];

		it.each(XSS_PAYLOADS)('neutralizes XSS payload: %s', (payload) => {
			const result = sanitizeHtml(payload);
			expect(result).not.toContain('<script');
			expect(result).not.toContain('onerror');
			expect(result).not.toContain('onclick');
			expect(result).not.toContain('onload');
			expect(result).not.toContain('onfocus');
			expect(result).not.toMatch(/href=["']?\s*javascript:/i);
			expect(result).not.toContain('<svg');
			expect(result).not.toContain('<iframe');
			expect(result).not.toContain('<object');
			expect(result).not.toContain('<embed');
			expect(result).not.toContain('<img');
		});
	});

	// The string checks above can miss markup that only becomes dangerous once a browser parses it,
	// so parse the output as a browser would and hold what comes out to our allow-list.
	describe('allows only our tags, attributes and link schemes, as a browser parses them', () => {
		const ALLOWED_ATTRIBUTES: Record<string, string[]> = {
			SPAN: ['class', 'data-word', 'data-lemma'],
			A: ['class', 'href', 'target', 'rel'],
			EM: ['class'],
			STRONG: ['class'],
			BR: ['class'],
			P: ['class'],
			MARK: ['class'],
			I: ['class'],
			B: ['class']
		};

		const HOSTILE = [
			// every allowed tag, carrying attributes it is not allowed
			'<span style="x" id="x" onmouseover="alert(1)" data-word="w" data-other="x">x</span>',
			'<p onclick="alert(1)" class="ok">x</p><b onfocus=alert(1) tabindex=0>x</b><i is="x-y">x</i>',
			'<a href="/ok" ping="https://evil.test" download onclick="alert(1)" srcdoc="x">x</a>',
			'<em data-word="only-on-span">x</em><mark slot="x">x</mark><strong part="x">x</strong><br id="x">',
			// link schemes, hidden in the ways browsers forgive
			'<a href="java\nscript:alert(1)">x</a>',
			'<a href="java&#x09;script:alert(1)">x</a>',
			'<a href="&#106;avascript&colon;alert(1)">x</a>',
			'<a href="\u0001javascript:alert(1)">x</a>',
			'<a href="java<!-- -->script:alert(1)">x</a>',
			'<a href="data:text/html;base64,PHNjcmlwdD4=">x</a>',
			'<a href="blob:https://evil.test/1">x</a><a href="file:///etc/passwd">x</a>',
			// text the sanitizer and a browser might tokenize differently
			'<textarea></textarea/><img src=x onerror=alert(1)>',
			'<xmp></xmp/><img src=x onerror=alert(1)>',
			'<noscript><p title="</noscript><img src=x onerror=alert(1)>">',
			'<p><noscript></p><img src=x onerror=alert(1)></noscript>',
			'<p>x</p><![CDATA[ x > <img src=x onerror=alert(1)>]]>',
			'<!--><img src=x onerror=alert(1)>--><!--x--!><img src=x onerror=alert(1)>',
			'<style><a title="</style><img src=x onerror=alert(1)>">',
			'<title><a title="</title><img src=x onerror=alert(1)>">',
			'<scr<script>ipt>alert(1)</scr</script>ipt>',
			'&lt;img src=x onerror=alert(1)&gt;',
			'<a href="x" title="&quot;><img src=x onerror=alert(1)>">x</a>',
			'<span class="&quot;><img src=x onerror=alert(1)>">x</span>',
			// svg, math and other elements that carry URLs
			'<svg><a><animate attributeName="xlink:href:x" values="javascript:alert(1)"/><text>x</text></a></svg>',
			'<svg><a><set attributeName="href" to="#ok;javascript:alert(1)"/></a></svg>',
			'<svg><style><img src=x onerror=alert(1)></style></svg>',
			'<math href="javascript:alert(1)"><mi xlink:href="data:x,<script>alert(1)</script>">x</mi></math>',
			'<form action="javascript:alert(1)"><button formaction="javascript:alert(1)">x</button></form>',
			'<meta http-equiv="refresh" content="0;url=javascript:alert(1)"><base href="//evil.test">',
			'<template><img src=x onerror=alert(1)></template><link rel=stylesheet href="//evil.test">'
		];

		it.each(HOSTILE)('%s', (payload) => {
			const document = new DOMParser().parseFromString(
				`<body>${sanitizeHtml(payload)}</body>`,
				'text/html'
			);
			for (const element of document.body.querySelectorAll('*')) {
				expect(Object.keys(ALLOWED_ATTRIBUTES)).toContain(element.tagName);
				for (const name of element.getAttributeNames()) {
					expect(ALLOWED_ATTRIBUTES[element.tagName]).toContain(name);
				}
				if (element.hasAttribute('href')) {
					const { protocol } = new URL(element.getAttribute('href')!, 'https://site.test');
					expect(['http:', 'https:', 'mailto:']).toContain(protocol);
				}
			}
			expect(document.head.children).toHaveLength(0);
			expect(document.body.attributes).toHaveLength(0);
		});

		it('gives every link a safe rel, whatever the input asked for', () => {
			const html = '<a href="https://ok.test" target="_blank" rel="opener">x</a>';
			expect(sanitizeHtml(html)).toBe(
				'<a href="https://ok.test" target="_blank" rel="noopener noreferrer">x</a>'
			);
		});

		it('keeps mailto links and the text of removed elements', () => {
			expect(sanitizeHtml('<a href="mailto:a@ok.test">mail</a>')).toContain(
				'href="mailto:a@ok.test"'
			);
			expect(sanitizeHtml('<div>Καλημέρα <u>κόσμε</u> &amp; υγεία</div>')).toBe(
				'Καλημέρα κόσμε &amp; υγεία'
			);
		});
	});

	describe('preserves legitimate content', () => {
		it('preserves allowed tags', () => {
			const html = '<span class="hz-foreign-text">слово</span>';
			expect(sanitizeHtml(html)).toBe(html);
		});

		it('preserves links with safe hrefs', () => {
			const html = '<a href="/language/uk/lemma/test" class="word-link">test</a>';
			const result = sanitizeHtml(html);
			expect(result).toContain('href="/language/uk/lemma/test"');
			expect(result).toContain('class="word-link"');
			expect(result).toContain('rel="noopener noreferrer"');
		});

		it('preserves br tags', () => {
			const html = 'line 1<br>line 2<br>line 3';
			const result = sanitizeHtml(html);
			// sanitize-html outputs <br /> (XHTML style), both are valid
			expect(result).toMatch(/line 1<br\s*\/?>line 2<br\s*\/?>line 3/);
		});

		it('preserves formatting tags', () => {
			const html = '<em>italic</em> <strong>bold</strong> <mark>highlighted</mark>';
			expect(sanitizeHtml(html)).toBe(html);
		});

		it('preserves data attributes', () => {
			const html = '<span data-word="test" data-lemma="test">test</span>';
			expect(sanitizeHtml(html)).toContain('data-word="test"');
			expect(sanitizeHtml(html)).toContain('data-lemma="test"');
		});

		it('preserves paragraph tags', () => {
			const html = '<p>Paragraph 1</p><p>Paragraph 2</p>';
			expect(sanitizeHtml(html)).toBe(html);
		});
	});

	describe('edge cases', () => {
		it('handles null input', () => {
			expect(sanitizeHtml(null)).toBe('');
		});

		it('handles undefined input', () => {
			expect(sanitizeHtml(undefined)).toBe('');
		});

		it('handles empty string', () => {
			expect(sanitizeHtml('')).toBe('');
		});

		it('handles plain text', () => {
			expect(sanitizeHtml('just plain text')).toBe('just plain text');
		});

		it('is stable on multiple calls', () => {
			const html = '<span class="test">content</span>';
			const result1 = sanitizeHtml(html);
			const result2 = sanitizeHtml(html);
			const result3 = sanitizeHtml(result1);
			expect(result1).toBe(result2);
			expect(result1).toBe(result3);
		});
	});
});

describe('escapeHtml', () => {
	it('escapes HTML entities', () => {
		expect(escapeHtml('<script>alert(1)</script>')).toBe('&lt;script&gt;alert(1)&lt;/script&gt;');
	});

	it('escapes quotes', () => {
		expect(escapeHtml('say "hello" & \'goodbye\'')).toBe(
			'say &quot;hello&quot; &amp; &#039;goodbye&#039;'
		);
	});

	it('handles plain text unchanged', () => {
		expect(escapeHtml('plain text')).toBe('plain text');
	});
});
