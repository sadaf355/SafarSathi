import { describe, expect, it } from 'vitest';
import { isSafeHttpUrl } from './safeUrl';

describe('isSafeHttpUrl', () => {
  it.each(['https://mastodon.social/@a/1', 'http://example.org/x?y=1#z'])('accepts %s', (url) => {
    expect(isSafeHttpUrl(url)).toBe(true);
  });

  it.each([
    'javascript:alert(1)', 'JaVaScRiPt:alert(1)', 'data:text/html,<script>1</script>', 'vbscript:x', 'ftp://example.org/f',
    '//evil.example/x', 'https://', 'http://user:pass@example.org/', 'https://exa mple.org', 'https://example.org/\nx',
    'https://example.org/\u202eevil', '', null, undefined, `https://e.org/${'a'.repeat(500)}`,
  ])('rejects %s', (url) => {
    expect(isSafeHttpUrl(url as string | null | undefined)).toBe(false);
  });
});
