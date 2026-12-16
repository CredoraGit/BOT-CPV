import { existsSync, readFileSync } from 'node:fs';
import { expect, it } from 'vitest';

import { buildTokens } from '../../scripts/build-tokens.mjs';

// The design folder is not copied into the Docker image, so this runs from the project only.
it.skipIf(!existsSync('../design'))('tokens.css matches the design system', () => {
  expect(readFileSync('src/styles/tokens.css', 'utf8').replaceAll('\r\n', '\n')).toBe(buildTokens());
});
