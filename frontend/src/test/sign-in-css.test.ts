import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

const css = readFileSync('src/pages/sign-in.css', 'utf8');

describe('sign-in animations', () => {
  it('names a keyframe in every animation shortcut', () => {
    // A shortcut without a name is built into "animation: none", and the robot stands still.
    const names = new Set([...css.matchAll(/@keyframes\s+([\w-]+)/g)].map((m) => m[1]));
    const shortcuts = [...css.matchAll(/animation:\s*([^;]+);/g)].map((m) => (m[1] ?? '').trim());
    expect(shortcuts.length).toBeGreaterThan(5);
    for (const value of shortcuts) {
      if (value === 'none') continue;
      expect(value.split(/\s+/).some((word) => names.has(word)), value).toBe(true);
    }
  });
});
