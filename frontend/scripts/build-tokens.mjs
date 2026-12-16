// Turns the Credora design tokens into CSS variables and Tailwind classes.
//   npm run tokens
import { readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';

const SOURCE = join(import.meta.dirname, '../../design/ds/credora/tokens.json');
const TARGET = join(import.meta.dirname, '../src/styles/tokens.css');

export function buildTokens() {
  const tokens = JSON.parse(readFileSync(SOURCE, 'utf8'));
  // Version 1 uses the light theme only.
  const light = (t) => (typeof t.value === 'string' ? t.value : t.value.light);
  const short = (t, prefix) => t.name.replace(`${prefix}-`, '');
  const lines = [
    ...tokens.color.tokens.map((t) => `--color-${t.name}: ${light(t)};`),
    ...Object.entries(tokens.type.families).map(([name, value]) => `--font-${name}: ${value};`),
    ...tokens.radius.tokens.map((t) => `--radius-${short(t, 'radius')}: ${t.value};`),
    ...tokens.shadow.tokens.map((t) => `--shadow-${short(t, 'shadow')}: ${light(t)};`),
    ...tokens.duration.tokens.map((t) => `--duration-${short(t, 'duration')}: ${t.value};`),
  ];
  return `/* Generated from design/ds/credora/tokens.json by "npm run tokens". Do not edit. */\n@theme static {\n${lines.map((l) => `  ${l}`).join('\n')}\n}\n`;
}

if (process.argv[1] === import.meta.filename) writeFileSync(TARGET, buildTokens());
