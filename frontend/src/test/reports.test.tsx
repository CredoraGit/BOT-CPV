import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';

import { dayAndTime, periodLabel } from '../period';
import { open } from './open';
import { Refusal, USER, fakeServer } from './server';

const LINE = {
  id: 12,
  number: 'CPV-12',
  process_name: 'ENBD',
  master_id: 5,
  master_name: 'Cards',
  inserted_at: '2030-01-02T05:20:00Z',
  called_at: '2030-01-02T05:21:00Z',
  dnc: 'Clear',
  call: 'No answer',
  disposition: 'Call not successful',
  name: 'Omar Example',
  mobile: '•••••• 0010',
  reference: 'APP-1',
  values: ['Platinum'],
  attempts: [
    { at: '2030-01-02T05:21:00Z', result: 'No answer' },
    { at: '2030-01-02T06:21:00Z', result: 'Scheduled' },
  ],
  email_sent_at: null,
  email: 'Not sent',
};
const DATA = {
  start: '2030-01-02',
  end: '2030-01-02',
  today: '2030-01-02',
  page_size: 50,
  summary: { cases: 120, verified: 80, failed: 7, not_successful: 9, dnc_hits: 5, emails_sent: 4, tech_errors: 3 },
  columns: ['Card'],
  lines: [LINE],
};
const MASTERS = [
  { id: 5, name: 'Cards', process_id: 1, process_name: 'ENBD' },
  { id: 8, name: 'Cards', process_id: 2, process_name: 'RAK' },
  { id: 9, name: 'Loans', process_id: 2, process_name: 'RAK' },
];
const CASE = {
  id: 12,
  fields: [{ name: 'Emirates ID', value: '•••••• 7215', masked: true, editable: false }],
  history: [{ at: LINE.inserted_at, by: 'Power Automate', title: 'Case received', tone: 'neutral', notes: [], edits: [], comment: null }],
};
const EXPORT = 'POST /reports/cpv/export';
const server = (replies = {}) =>
  fakeServer({
    'GET /auth/state': USER,
    'GET /reports/cpv/choices': MASTERS,
    'POST /reports/cpv': DATA,
    'GET /cases/12': CASE,
    ...replies,
  });
const options = (label: string) =>
  within(screen.getByLabelText(label))
    .getAllByRole('option')
    .map((option) => option.textContent);

describe('CPV report', () => {
  it('shows one line per case', async () => {
    server();
    open('/reports');
    const cells = within(await screen.findByRole('row', { name: /CPV-12/ })).getAllByRole('cell');
    expect(cells.map((cell) => cell.textContent)).toEqual([
      'ENBD',
      '2 Jan 09:20',
      '2 Jan 09:21',
      'Clear',
      'No answer',
      'Call not successful',
      'Cards',
      'Omar Example',
      '•••••• 0010',
      'APP-1',
      'Platinum',
      '2 Jan 09:21No answer',
      '2 Jan 10:21Scheduled',
      '—',
      '—',
      'Not sent',
    ]);
    expect(screen.getByRole('status').textContent).toBe('120 cases');
    await userEvent.click(screen.getByLabelText('Show case detail columns'));
    expect(screen.queryByText('Omar Example')).toBeNull();
    expect(screen.getByRole('columnheader', { name: 'Attempt 1' })).toBeTruthy();
  });

  it('sends the filters in the body and starts again at the first page', async () => {
    const calls = server();
    open('/reports');
    await screen.findByRole('row', { name: /CPV-12/ });
    const last = () => calls.filter((call) => call.key === 'POST /reports/cpv').at(-1)?.body;
    await userEvent.click(screen.getByRole('button', { name: 'Page 3' }));
    await waitFor(() => expect(last()).toMatchObject({ page: 2 }));

    expect(options('CPV Master')).toEqual(['All CPV Masters', 'ENBD · Cards', 'RAK · Cards', 'Loans']);
    await userEvent.selectOptions(screen.getByLabelText('Process'), 'RAK');
    expect(options('CPV Master')).toEqual(['All CPV Masters', 'RAK · Cards', 'Loans']);
    await userEvent.selectOptions(screen.getByLabelText('CPV Master'), 'Loans');
    await userEvent.selectOptions(screen.getByLabelText('Call status'), 'Busy');
    await userEvent.type(screen.getByLabelText('Search report'), ' Omar ');
    await waitFor(() =>
      expect(last()).toMatchObject({ process_id: 2, master_id: 9, call: 'Busy', text: 'Omar', range: 'today', page: 0 }),
    );
    // Another process has other CPV Masters.
    await userEvent.selectOptions(screen.getByLabelText('Process'), 'ENBD');
    await waitFor(() => expect(last()).toMatchObject({ process_id: 1, master_id: null }));
    await userEvent.click(screen.getByRole('button', { name: 'Reset' }));
    await waitFor(() => expect(last()).toMatchObject({ process_id: null, call: null, text: '' }));
  });

  it('opens a case with all fields and its timeline', async () => {
    server();
    open('/reports');
    await userEvent.click(await screen.findByRole('row', { name: /CPV-12/ }));
    const drawer = within(await screen.findByRole('dialog', { name: 'CPV-12' }));
    expect(await drawer.findByText('•••••• 7215')).toBeTruthy();
    expect(drawer.getByText('Case received')).toBeTruthy();
    expect(drawer.getByText('2 Jan 09:20 · Power Automate')).toBeTruthy();
    expect(drawer.getByRole('link').getAttribute('href')).toBe('/cpv-masters/5/cases/12');
    await userEvent.click(drawer.getByRole('button', { name: 'Close' }));
    expect(screen.queryByRole('dialog')).toBeNull();
  });

  it('exports what is filtered, or says why not', async () => {
    const calls = server({ [EXPORT]: new Refusal(400, '60,000 cases are too many for one file.') });
    open('/reports');
    await screen.findByRole('row', { name: /CPV-12/ });
    await userEvent.selectOptions(screen.getByLabelText('DNC status'), 'DNC hit');
    await userEvent.click(screen.getByRole('button', { name: 'Export' }));
    await userEvent.click(screen.getByRole('button', { name: 'CSV (.csv)' }));
    expect((await screen.findByRole('alert')).textContent).toBe('60,000 cases are too many for one file.');
    expect(calls.find((call) => call.key === EXPORT)?.body).toMatchObject({ format: 'csv', dnc: 'DNC hit' });
    expect(screen.queryByRole('group', { name: 'Export as' })).toBeNull();
  });

  it('says when nothing matches', async () => {
    server({ 'POST /reports/cpv': { ...DATA, summary: { ...DATA.summary, cases: 0 }, lines: [] } });
    open('/reports');
    expect(await screen.findByText('No cases match these filters.')).toBeTruthy();
    expect(screen.getByRole<HTMLButtonElement>('button', { name: 'Export' }).disabled).toBe(true);
  });
});

it('writes times and periods', () => {
  vi.stubEnv('TZ', 'America/New_York');
  // Already the next day in Dubai.
  expect(dayAndTime('2030-01-01T21:05:00Z')).toBe('2 Jan 01:05');
  expect(dayAndTime(null)).toBe('—');
  expect(periodLabel('2030-01-02', '2030-01-02', '2030-01-02')).toBe('Today');
  expect(periodLabel('2029-12-27', '2030-01-02', '2030-01-02')).toBe('Last 7 days');
  expect(periodLabel('2029-12-27', '2029-12-28', '2030-01-02')).toBe('27 Dec 2029 – 28 Dec 2029');
  vi.unstubAllEnvs();
});
