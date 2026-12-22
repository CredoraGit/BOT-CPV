import { readFileSync, readdirSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';

/** Every stylesheet of the signed-in pages. The sign-in page sizes itself. */
function stylesheets(folder = 'src'): string[] {
  return readdirSync(folder, { withFileTypes: true }).flatMap((entry) => {
    const path = join(folder, entry.name);
    if (entry.isDirectory()) return stylesheets(path);
    return entry.name.endsWith('.css') && entry.name !== 'sign-in.css' ? [path] : [];
  });
}

describe('Screen size', () => {
  it('grows the app on large screens only', () => {
    const css = readFileSync('src/styles/index.css', 'utf8');
    expect(css).toContain('zoom: var(--app-zoom)');
    expect(css).toMatch(/@media \(min-width: 1600px\)/);
  });

  it('sizes to the screen height with --screen-h, which stays right when the app is zoomed', () => {
    for (const path of stylesheets()) {
      const css = readFileSync(path, 'utf8').replace('--screen-h: calc(100vh / var(--app-zoom))', '');
      // 100dvh is only used by the phone menu, which is never zoomed.
      expect(css.match(/\b100vh\b/g) ?? [], path).toEqual([]);
    }
  });
});
