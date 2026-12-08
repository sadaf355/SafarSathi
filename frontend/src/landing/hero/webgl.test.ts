import { describe, expect, it } from 'vitest';
import { shouldUseWebgl } from './webgl';

function fakeWindow({ search = '', narrow = false, connection }: { search?: string; narrow?: boolean; connection?: object } = {}) {
  return {
    location: { search },
    matchMedia: (query: string) => ({ matches: narrow && query.includes('max-width: 767px') }),
    navigator: { connection },
  } as unknown as Window;
}

describe('shouldUseWebgl', () => {
  it('uses the 3D scene on a wide screen with a normal connection', () => {
    expect(shouldUseWebgl(fakeWindow())).toBe(true);
    expect(shouldUseWebgl(fakeWindow({ connection: { effectiveType: '4g', saveData: false } }))).toBe(true);
  });

  it('never loads it on a phone-sized screen', () => {
    expect(shouldUseWebgl(fakeWindow({ narrow: true }))).toBe(false);
  });

  it('respects data-saver and 2G-class connections', () => {
    expect(shouldUseWebgl(fakeWindow({ connection: { saveData: true } }))).toBe(false);
    expect(shouldUseWebgl(fakeWindow({ connection: { effectiveType: '2g' } }))).toBe(false);
    expect(shouldUseWebgl(fakeWindow({ connection: { effectiveType: 'slow-2g' } }))).toBe(false);
  });

  it('can be forced off with ?hero=static', () => {
    expect(shouldUseWebgl(fakeWindow({ search: '?hero=static' }))).toBe(false);
  });

  it('tolerates browsers without matchMedia or the connection API', () => {
    const bare = { location: { search: '' }, navigator: {} } as unknown as Window;
    expect(shouldUseWebgl(bare)).toBe(true);
  });
});
