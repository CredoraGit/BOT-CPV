import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';

import { download } from '../api';
import { open } from './open';
import { ADMIN, Refusal, USER, fakeServer } from './server';

const zero = [0, 0, 0];
const row = (name: string, master_id: number | null, figures = {}) => ({
  name,
  master_id,
  dnc_enabled: true,
  figures: { received: zero, verified: zero, progress: zero, review: zero, email: zero, tech: zero, dnc: zero, ...figures },
});
const DATA = {
  updated_at: '2030-01-02T07:30:00Z',
  process_id: null,
  processes: [
    { id: 1, name: 'ENBD' },
    { id: 2, name: 'RAK' },
  ],
  start: '2030-01-02',
  end: '2030-01-02',
  by_hour: true,
  moments: [9, 10, 11],
  rows: [
    row('ENBD', 5, { received: [1, 5, 4], verified: [1, 3, 2], review: [0, 1, 2], email: [0, 1, 0], dnc: [0, 1, 0] }),
    row('RAK', 8, { received: [0, 0, 2], verified: [0, 0, 2] }),
  ],
  previous_received: 10,
  previous_verified: 8,
  dnc_limit_percent: 5,
  calls: { connect_rate: 0.664, average_seconds: 161.2, per_case: 1.42 },
  retries_queued: 4,
  attention: [
    { kind: 'review', count: 7, text: 'Waiting for QA · most in ENBD Cards', master_id: 5 },
    { kind: 'tech', count: 2, text: 'The calling system refused the call', master_id: 8 },
    { kind: 'queued', count: 3, text: 'Waiting for calling hours · opens 09:00', master_id: null },
  ],
  health: [
    { name: 'Email CPV API', state: 'warn', text: 'Degraded · 2 of 10 failed', average_ms: 2100, ticks: ['idle', 'warn'] },
  ],
};
const TODAY = 'GET /dashboard?range=today';
const server = (replies = {}, user: unknown = USER) => fakeServer({ 'GET /auth/state': user, [TODAY]: DATA, ...replies });
const section = (name: string) => screen.findByRole('region', { name });
const links = async (name: string) =>
  within(await section(name))
    .getAllByRole('link')
    .map((link) => link.getAttribute('href'));

describe('Dashboard', () => {
  it('adds the numbers of all processes', async () => {
    server();
    open('/dashboard');
    const top = await section('Verification');
    expect(top.textContent).toContain('All processes · Today');
    // 12 received instead of 10; 8 of 12 verified (67%) instead of 8 of 10 (80%).
    expect(top.textContent).toContain('Received12 ↗up 20%');
    expect(top.textContent).toContain('Verified rate67% ↘down 13%');
    expect(top.textContent).toContain('DNC hits1 8.3% of cases');
    const outcomes = await section('Outcomes & exceptions');
    expect(outcomes.textContent).toContain('Verified 66.7%Manual review 25.0%Email CPV 8.3%');
    const health = await section('Bot & system health');
    for (const text of ['66%', '2m 41s', '1.4', '2.1 s', 'Degraded · 2 of 10 failed']) {
      expect(health.textContent).toContain(text);
    }
  });

  it('opens the cases behind the numbers', async () => {
    server();
    open('/dashboard');
    const name = 'Cases by process';
    expect(await links(name)).toEqual(['/cpv-masters/5/cases', '/cpv-masters/8/cases']);
    await userEvent.click(screen.getByRole('button', { name: 'Needs review' }));
    expect(await links(name)).toEqual(['/cpv-masters/5/cases?status=review', '/cpv-masters/8/cases?status=review']);
    expect((await section(name)).textContent).toContain('3 to review');
    // Chart view is shown first.
    expect(screen.getByLabelText<HTMLSelectElement>('View').value).toBe('chart');
    expect((await section(name)).textContent).toContain('PER HOUR · 09:00 → 11:00');
    await userEvent.selectOptions(screen.getByLabelText('View'), 'List view');
    expect((await section(name)).textContent).not.toContain('PER HOUR');
    expect(await links('Needs attention')).toEqual([
      '/cpv-masters/5/cases?status=review',
      '/cpv-masters/8/cases?status=tech',
    ]);
  });

  it('sends an Admin to the tech errors page', async () => {
    server({}, ADMIN);
    open('/dashboard');
    expect(await links('Needs attention')).toContain('/tech-errors');
  });

  it('warns about old cases and a missing backup', async () => {
    const attention = [
      { kind: 'expiring', count: 2, text: 'Still open after 80 days', master_id: 5 },
      { kind: 'backup', count: 3, text: 'Days without a backup', master_id: null },
    ];
    server({ [TODAY]: { ...DATA, attention } }, ADMIN);
    open('/dashboard');
    expect(await links('Needs attention')).toEqual(['/cpv-masters/5/cases?status=expiring']);
    expect((await section('Needs attention')).textContent).toContain('3BackupDays without a backup');
  });

  it('shows pending callbacks, and no connect rate before phase 2', async () => {
    const attention = [{ kind: 'callback', count: 12, text: 'Customer asked for a later call · next today 16:00', master_id: 5 }];
    const calls = { connect_rate: null, average_seconds: 95, per_case: 1.2 };
    server({ [TODAY]: { ...DATA, attention, calls } });
    open('/dashboard');
    expect(await links('Needs attention')).toEqual(['/cpv-masters/5/cases?status=callback']);
    expect((await section('Needs attention')).textContent).toContain('12Callbacks pending');
    expect((await section('Bot & system health')).textContent).toContain('—Connect rate · from phase 2');
  });

  it('shows the trend as a table and hides a series', async () => {
    server();
    open('/dashboard');
    const trend = within(await section('CPV operations trend'));
    await userEvent.click(trend.getByRole('button', { name: /Verified/ }));
    expect(trend.getByRole('button', { name: /Verified/ }).getAttribute('aria-pressed')).toBe('false');
    trend.getByRole('group').focus();
    await userEvent.keyboard('{ArrowLeft}{ArrowLeft}');
    expect(trend.getByRole('status').textContent).toBe('10:00Received 5Email CPV 1Review 1');
    await userEvent.click(trend.getByRole('button', { name: 'Table' }));
    expect(trend.getByRole('row', { name: '11:00 6 0 2 4' })).toBeTruthy();
  });

  it('loads the chosen process and dates', async () => {
    const one = 'GET /dashboard?range=today&process_id=2';
    const custom = 'GET /dashboard?range=custom&process_id=2&start=2029-12-01&end=2029-12-05';
    const rak = { ...DATA, process_id: 2, rows: [DATA.rows[1]] };
    const calls = server({ [one]: rak, [custom]: { ...rak, start: '2029-12-01', end: '2029-12-05' } });
    open('/dashboard');
    await section('Verification');
    await userEvent.selectOptions(screen.getByLabelText('Process'), 'RAK');
    await section('RAK · cases by CPV Master');
    await userEvent.click(screen.getByRole('button', { name: 'Custom' }));
    const form = within(screen.getByRole('form', { name: 'Custom date range' }));
    for (const [label, value] of [['From', '2029-12-01'], ['To', '2029-12-05']] as const) {
      await userEvent.clear(form.getByLabelText(label));
      await userEvent.type(form.getByLabelText(label), value);
    }
    await userEvent.click(form.getByRole('button', { name: 'Apply range' }));
    await screen.findByText('RAK · 1 Dec 2029 – 5 Dec 2029', { selector: 'span.text-xs' });
    expect(calls.map((call) => call.key)).toContain(custom);
    expect(screen.queryByRole('form')).toBeNull();
  });

  it('says when nothing can be shown', async () => {
    server({ [TODAY]: { ...DATA, processes: [], rows: [], attention: [] } });
    open('/dashboard');
    expect(await screen.findByText(/Ask your IT admin which processes/)).toBeTruthy();
  });

  it('shows why an export failed', async () => {
    server({ 'GET /dashboard/export?range=today': new Refusal(400, 'Choose both dates.') });
    open('/dashboard');
    await section('Verification');
    await userEvent.click(screen.getByRole('button', { name: 'Export' }));
    expect((await screen.findByRole('alert')).textContent).toBe('Choose both dates.');
  });
});

it('saves a file under the name the server gives', async () => {
  vi.stubGlobal('fetch', async () =>
    new Response('file', { headers: { 'Content-Disposition': 'attachment; filename="cpv-dashboard.xlsx"' } }),
  );
  URL.createObjectURL = vi.fn(() => 'blob:x');
  URL.revokeObjectURL = vi.fn();
  const saved: string[] = [];
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
    saved.push(this.download);
  });
  await download('/dashboard/export');
  await waitFor(() => expect(saved).toEqual(['cpv-dashboard.xlsx']));
});
