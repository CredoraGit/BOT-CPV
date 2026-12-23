import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';

import { agingText, agingTone, shortTime } from '../pages/CaseTable';
import { dubaiToday, periodDates } from '../components/DayRange';
import { linePath } from '../components/chart';
import { open } from './open';
import { ADMIN, Refusal, USER, fakeServer } from './server';

const ROW = {
  id: 10422,
  number: 'CPV-10422',
  master_id: 1,
  master_name: 'ENBD Cards',
  process_name: 'ENBD',
  name: 'Omar Example',
  reference: 'APP-1',
  mobile: '•••••• 4821',
  status: { label: 'CPV failed — review', tone: 'warning' },
  updated_at: new Date().toISOString(),
};
const LIST = { total: 1, page_size: 50, cases: [ROW] };
const TABS = {
  name: 'ENBD Cards',
  process_name: 'ENBD',
  masters: [
    { id: 1, name: 'ENBD Cards' },
    { id: 2, name: 'ENBD Loans' },
  ],
};
const CASE = {
  id: 10422,
  number: 'CPV-10422',
  master_id: 1,
  name: 'Omar Example',
  reference: 'APP-1',
  status: ROW.status,
  in_review: true,
  round_no: 2,
  max_reinitiations: 3,
  not_allowed_because: null,
  needs_admin_for_masked: true,
  tech_error: null,
  failure_reason: 'Date of birth did not match.',
  fields: [
    { name: 'Mobile', value: '•••••• 4821', masked: true, editable: false },
    { name: 'Product', value: 'Platinum', masked: false, editable: true },
  ],
  calls: {
    lines: [
      { number: 1, at: ROW.updated_at, result: 'Customer not reached or not verified', tag: 'Call Not Success', tone: 'warning' },
      { number: 2, at: ROW.updated_at, result: 'Date of birth did not match.', tag: 'Verification failed', tone: 'danger' },
    ],
    retries: 'Retries used: 1 of 2',
  },
  callback: null,
  transcript: 'Bot: Hello',
  history: [
    {
      at: ROW.updated_at,
      by: 'QA',
      title: 'Call re-initiated — DNC check',
      tone: 'brand',
      notes: [],
      edits: [{ field: 'Product', old: 'Gold', new: 'Platinum' }],
      comment: 'Was wrong',
    },
  ],
};
const figures = {
  received: 12,
  verified: 8,
  in_progress: 3,
  to_review: 1,
  tech_errors: 0,
  received_per_hour: [4, 8],
  verified_per_hour: [2, 6],
};
const OVERVIEW = {
  start_hour: 9,
  lanes: [
    { process_id: 1, process_name: 'ENBD', masked_hidden: true, masters: [{ id: 1, name: 'ENBD Cards', figures }] },
  ],
  activity: [{ id: 10422, text: 'CPV-10422 · ENBD Cards · Queued', tone: 'info' }],
};
const server = (replies = {}, user: unknown = USER) =>
  fakeServer({
    'GET /auth/state': user,
    'GET /cases/masters/1': TABS,
    'POST /cases/search': LIST,
    'GET /cases/10422': CASE,
    'GET /cases/overview': OVERVIEW,
    ...replies,
  });
const PATH = '/cpv-masters/1/cases';

describe('CPV Master for users', () => {
  it('shows the figures and opens the cases', async () => {
    server();
    open('/cpv-masters');
    const card = await screen.findByRole('link', { name: 'Open cases of ENBD Cards' });
    expect(card.textContent).toContain('12TODAY');
    expect(screen.getByText('Masked fields hidden')).toBeTruthy();
    await userEvent.click(card);
    expect(await screen.findByRole('link', { name: 'CPV-10422' })).toBeTruthy();
    expect(screen.getByRole('link', { name: 'ENBD Cards' }).getAttribute('aria-current')).toBe('page');
  });

  it('searches all cases without putting the text in an address', async () => {
    const calls = server();
    open('/cpv-masters');
    await userEvent.type(await screen.findByLabelText('Search all my cases'), 'omar');
    expect(await screen.findByRole('link', { name: 'CPV-10422' })).toBeTruthy();
    const search = calls.filter((call) => call.key === 'POST /cases/search').at(-1)!;
    expect(search.body).toEqual({ master_id: null, filter: 'all', text: 'omar', page: 0 });
    expect(calls.some((call) => call.key.includes('omar'))).toBe(false);
  });

  it('draws one point per hour', () => {
    const size = { width: 300, height: 110, pad: 8, max: 10 };
    expect(linePath([0, 10], size)).toBe('M0.0 102.0 L300.0 8.0');
    expect(linePath([5], size)).toBe('M0.0 55.0 L300.0 55.0');
  });
});

describe('Cases', () => {
  it('filters by status', async () => {
    const calls = server();
    open(PATH);
    await userEvent.click(await screen.findByRole('button', { name: 'Manual review' }));
    await waitFor(() => expect(calls.at(-1)!.body?.filter).toBe('review'));
    expect(screen.getByRole('button', { name: 'Manual review' }).getAttribute('aria-pressed')).toBe('true');
  });

  it('sends only what was changed, with the comment and the round', async () => {
    const calls = server({ 'POST /cases/10422/reinitiate': undefined });
    open(`${PATH}/10422`);
    const product = await screen.findByLabelText<HTMLInputElement>('Product');
    expect(screen.getByLabelText<HTMLInputElement>(/Mobile/).readOnly).toBe(true);
    expect(screen.getByText('Ask an Admin to correct masked fields.')).toBeTruthy();
    expect(screen.getByText(/Re-initiated 1 of 3 times/)).toBeTruthy();
    const button = screen.getByRole<HTMLButtonElement>('button', { name: 'Re-initiate call' });
    expect(button.disabled).toBe(true);

    await userEvent.clear(product);
    await userEvent.type(product, 'Gold');
    await userEvent.type(screen.getByLabelText(/What did you fix/), 'Wrong card');
    await userEvent.click(button);
    expect(await screen.findByText('The call was re-initiated.')).toBeTruthy();
    expect(calls.find((call) => call.key.endsWith('/reinitiate'))!.body).toEqual({
      round_no: 2,
      values: { Product: 'Gold' },
      comment: 'Wrong card',
    });
    const history = screen.getByRole('region', { name: 'History' });
    expect(within(history).getByText(/Gold → Platinum/)).toBeTruthy();
    expect(within(history).getByText('“Was wrong”')).toBeTruthy();
  });

  it('keeps what was typed when the server refuses it', async () => {
    server({ 'POST /cases/10422/reinitiate': new Refusal(400, 'Someone else has already changed this case.') });
    open(`${PATH}/10422`);
    await userEvent.type(await screen.findByLabelText(/What did you fix/), 'Fixed');
    await userEvent.click(screen.getByRole('button', { name: 'Re-initiate call' }));
    expect((await screen.findByRole('alert')).textContent).toContain('Someone else');
    expect(screen.getByLabelText<HTMLTextAreaElement>(/What did you fix/).value).toBe('Fixed');
  });

  it('is read-only outside manual review', async () => {
    const fields = CASE.fields.map((field) => ({ ...field, editable: false }));
    server({ 'GET /cases/10422': { ...CASE, in_review: false, fields } });
    open(`${PATH}/10422`);
    expect((await screen.findByLabelText<HTMLInputElement>('Product')).readOnly).toBe(true);
    expect(screen.queryByRole('button', { name: 'Re-initiate call' })).toBeNull();
  });

  it('lets only Admins re-initiate a tech error', async () => {
    const tech_error = { reason: 'The calling system could not be reached', maybe_contacted: true };
    const data = { ...CASE, in_review: false, failure_reason: null, tech_error };
    server({ 'GET /cases/10422': data });
    const page = open(`${PATH}/10422`);
    expect(await screen.findByText(/An Admin then re-initiates/)).toBeTruthy();
    page.unmount();

    server({ 'GET /cases/10422': data }, ADMIN);
    open(`${PATH}/10422`);
    await userEvent.click(await screen.findByRole('button', { name: 'Re-initiate' }));
    expect(screen.getByRole('dialog').textContent).toContain('may already have been contacted');
  });

  it('shows times of today short, and always in Dubai time', () => {
    const now = new Date('2026-12-17T12:00:00Z');
    expect(shortTime('2026-12-17T06:18:00Z', now)).toBe('10:18');
    expect(shortTime('2026-12-16T21:30:00Z', now)).toBe('01:30');
    expect(shortTime('2026-12-16T06:18:00Z', now)).toBe('16 Dec, 10:18');
  });
});

describe('Customer callbacks', () => {
  const CALLBACK = {
    ...CASE,
    status: { label: 'Callback · 22 Dec 16:00', tone: 'callback' },
    in_review: false,
    failure_reason: null,
    calls: {
      lines: [
        { number: 1, at: ROW.updated_at, result: 'Customer asked to be called on 22 Dec 16:00', tag: 'Call back', tone: 'callback' },
        { number: 2, at: '2026-12-22T12:00:00Z', result: "Callback at the customer's request", tag: 'Planned', tone: 'info' },
      ],
      retries: 'Retries used: 0 of 2',
    },
    callback: { at: '2026-12-22T12:00:00Z', note: 'Driving', outside_hours: true },
  };

  it('shows the time asked, the note and the calls', async () => {
    server({ 'GET /cases/10422': CALLBACK });
    open(`${PATH}/10422`);
    const note = await screen.findByRole('note');
    expect(note.textContent).toContain('Callback scheduled: Tue, 22 Dec 2026, 16:00');
    expect(note.textContent).toContain('“Driving”');
    expect(note.textContent).toContain('outside calling hours');
    expect(screen.getByText('Planned')).toBeTruthy();
    expect(screen.getByText('Retries used: 0 of 2')).toBeTruthy();
  });

  it('has a filter for callbacks', async () => {
    const calls = server();
    open(PATH);
    await userEvent.click(await screen.findByRole('button', { name: 'Callback' }));
    await waitFor(() => {
      const search = calls.filter((call) => call.key === 'POST /cases/search').at(-1)!;
      expect((search.body as { filter: string }).filter).toBe('callback');
    });
  });
});

const COLUMNS = [
  { name: 'Customer Name', type: 'CUSTOMER_NAME', masked: false },
  { name: 'Mobile Number', type: 'MOBILE', masked: true },
  { name: 'Booking Date', type: 'BOOKING_DATE', masked: false },
];
const WIDE = {
  total: 2,
  page_size: 50,
  columns: COLUMNS,
  cases: [
    {
      ...ROW,
      received_at: ROW.updated_at,
      last_activity_at: ROW.updated_at,
      values: ['Omar Example', '•••••• 4821', '2026-12-15'],
      booking: 'valid',
      aging: { days: 9, closed: false },
    },
    {
      ...ROW,
      id: 10445,
      number: 'CPV-10445',
      received_at: ROW.updated_at,
      last_activity_at: ROW.updated_at,
      values: ['Yousef M.', '•••••• 5518', '17/12/2026'],
      booking: 'invalid',
      aging: null,
    },
  ],
};

describe('Cases of one CPV Master (v2.5)', () => {
  it('shows every field, the dates and the aging', async () => {
    server({ 'POST /cases/search': WIDE });
    open(PATH);
    const table = await screen.findByRole('table');
    const heads = within(table).getAllByRole('columnheader').map((cell) => cell.textContent);
    expect(heads).toEqual(['Case', 'CPV status', 'Customer Name', 'Mobile Number', 'Booking Date', 'Aging', 'Received', 'Last activity']);
    expect(within(table).getByLabelText('masked')).toBeTruthy();
    expect(screen.getByText('15 Dec 2026')).toBeTruthy();
    expect(screen.getByText('9 days').className).toContain('aging-late');
    expect(screen.getByText('17/12/2026 · not valid')).toBeTruthy();
    expect(await screen.findByText('2 cases')).toBeTruthy();
  });

  it('filters by the chosen date', async () => {
    const calls = server({ 'POST /cases/search': WIDE });
    open(PATH);
    await screen.findByRole('table');
    await userEvent.click(screen.getByRole('radio', { name: 'Booking date' }));
    await userEvent.click(screen.getByRole('button', { name: 'Today' }));
    const today = dubaiToday();
    await waitFor(() =>
      expect(calls.at(-1)!.body).toMatchObject({ master_id: 1, date_by: 'booking', date_from: today, date_to: today }),
    );
    await userEvent.click(screen.getByRole('button', { name: 'All dates' }));
    await waitFor(() => expect(calls.at(-1)!.body).toMatchObject({ date_by: 'booking', date_from: null, date_to: null }));
  });

  it('does not ask with the dates the wrong way round', async () => {
    const calls = server({ 'POST /cases/search': WIDE });
    open(PATH);
    await screen.findByRole('table');
    const asked = calls.length;
    const from = screen.getByLabelText('From date');
    await userEvent.type(from, '2026-12-20');
    await userEvent.type(screen.getByLabelText('To date'), '2026-12-10');
    expect(await screen.findByText('The From date is after the To date.')).toBeTruthy();
    expect(calls.slice(asked).some((call) => call.body?.date_from === '2026-12-20' && call.body?.date_to === '2026-12-10')).toBe(false);
  });

  it('opens the case in a panel that closes again', async () => {
    server({ 'POST /cases/search': WIDE });
    open(PATH);
    await userEvent.click(await screen.findByRole('link', { name: 'CPV-10422' }));
    const panel = await screen.findByRole('complementary', { name: 'Case detail' });
    await userEvent.click(await within(panel).findByRole('button', { name: 'Close case' }));
    await waitFor(() => expect(screen.queryByRole('complementary', { name: 'Case detail' })).toBeNull());
    await userEvent.click(screen.getByRole('link', { name: 'CPV-10422' }));
    await screen.findByRole('complementary', { name: 'Case detail' });
    await userEvent.keyboard('{Escape}');
    await waitFor(() => expect(screen.queryByRole('complementary', { name: 'Case detail' })).toBeNull());
  });

  it('words and colours the aging', () => {
    expect(agingText({ days: 0, closed: false })).toBe('Today');
    expect(agingText({ days: 1, closed: false })).toBe('1 day');
    expect(agingText({ days: 11, closed: true })).toBe('11 days · closed');
    expect([3, 4, 7, 8].map((days) => agingTone({ days, closed: false }))).toEqual(['aging-new', 'aging-due', 'aging-due', 'aging-late']);
    expect(agingTone({ days: 30, closed: true })).toBe('aging-closed');
  });

  it('counts periods in Dubai days', () => {
    expect(dubaiToday(new Date('2026-12-21T21:00:00Z'))).toBe('2026-12-22');
    expect(periodDates('7d', '2026-12-03')).toEqual({ from: '2026-11-27', to: '2026-12-03' });
    expect(periodDates('month', '2026-12-22')).toEqual({ from: '2026-12-01', to: '2026-12-22' });
    expect(periodDates('all', '2026-12-22')).toEqual({ from: '', to: '' });
  });
});
