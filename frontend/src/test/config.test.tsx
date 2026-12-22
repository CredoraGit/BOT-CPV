import { fireEvent, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';

import { guessType } from '../pages/FieldBuilder';
import { dubaiToday } from '../components/DayRange';
import { timeAgo } from '../pages/CpvMasters';
import { dayRanges } from '../pages/Processes';
import { open } from './open';
import { ADMIN, Refusal, USER, fakeServer } from './server';

const API = {
  name: 'Email CPV',
  description: '',
  raw_request: 'POST https://api.vendor.com/send',
  last_test_at: null,
  last_test_ok: null,
};
const process = (id: number, name: string, values = {}) => ({
  id,
  name,
  description: '',
  dnc_enabled: true,
  retry_count: 2,
  retry_gap_minutes: 60,
  calling_days: [1, 2, 3, 4, 5, 6],
  calling_from: '09:00',
  calling_to: '18:00',
  bot_process_id: null,
  email_api: null,
  masters: [],
  ...values,
});
const FIELDS = [
  { name: 'Customer Name', type: 'CUSTOMER_NAME', masked: false },
  { name: 'Mobile Number', type: 'MOBILE', masked: true },
];
const base = {
  'GET /auth/state': ADMIN,
  'GET /processes': {
    processes: [
      process(1, 'ENBD', { email_api: { ...API, last_test_ok: true }, masters: [{ id: 5, name: 'ENBD Cards' }] }),
      process(2, 'EIB', { calling_days: [], dnc_enabled: false }),
    ],
    approved_hosts: ['api.vendor.com'],
    secret_names: ['EIB_KEY'],
  },
  'GET /cpv-masters': {
    masters: [
      {
        id: 5,
        process_id: 1,
        process_name: 'ENBD',
        name: 'ENBD Cards',
        description: '',
        fields: FIELDS,
        no_calls_because: 'Bot file name is missing',
        no_emails_because: 'The process has no Email CPV API',
        bot_campaign_id: 42,
        bot_file_name: null,
        bot_card_name_field: 'Customer Name',
        bot_sales_agent_field: 'Mobile Number',
        bot_agent_code_field: null,
      },
    ],
    processes: [
      { id: 1, name: 'ENBD', master_count: 1 },
      { id: 2, name: 'EIB', master_count: 0 },
    ],
    tech_errors: 0,
  },
  'GET /cpv-masters/counts': {
    masters: [{ master_id: 5, total: 1204, verified: 1011, pending: 140, today: 186 }],
    total: 1204,
  },
};
const click = async (name: string | RegExp) => userEvent.click(await screen.findByRole('button', { name }));
const type = async (label: string | RegExp, text: string) => userEvent.type(await screen.findByLabelText(label), text);

describe('processes', () => {
  it('writes calling days as ranges', () => {
    expect(dayRanges([1, 2, 3, 4, 5, 6])).toBe('Mon–Sat');
    expect(dayRanges([1, 2, 4, 7])).toBe('Mon–Tue, Thu, Sun');
  });

  it('lists the settings and finds a process', async () => {
    fakeServer(base);
    open('/processes');
    const text = async (name: RegExp) => (await screen.findByRole('rowheader', { name })).closest('tr')!.textContent;
    expect(await text(/ENBD/)).toContain('On2Mon–Sat · 09:00–18:00Configured1 masterCards');
    expect(await text(/EIB/)).toContain('Off2Not setNot configured+ Create master');
    await type('Search processes', 'eib');
    expect(screen.queryByRole('rowheader', { name: /ENBD/ })).toBeNull();
    expect(screen.getByText('1 process')).toBeTruthy();
  });

  it('creates a process together with its email API', async () => {
    let refuse = true;
    const calls = fakeServer({
      ...base,
      'POST /processes/check-email-api': () => {
        const first = refuse;
        refuse = false;
        return first ? new Refusal(400, 'The server is not approved.') : undefined;
      },
      'POST /processes': { id: 3 },
    });
    open('/processes/new');
    await type(/^Name/, 'CBD');
    await click('Sat');
    await type('Bot process ID', '39');
    await click('Create');
    const window = within(await screen.findByRole('dialog', { name: 'Create API' }));
    const raw = 'POST https://api.vendor.com/send\n\n{"a": "{{Customer Email}}"}';
    fireEvent.change(window.getByLabelText(/raw request/), { target: { value: raw } });
    const saveApi = window.getByRole('button', { name: 'Save API' });
    await userEvent.click(saveApi);
    expect((await window.findByRole('alert')).textContent).toContain('not approved');
    await userEvent.click(saveApi);
    expect(await screen.findByText('Not tested')).toBeTruthy();
    // One API per process: there is nothing more to create.
    expect(screen.queryByRole('button', { name: 'Create' })).toBeNull();
    expect((screen.getByRole('button', { name: 'Test' }) as HTMLButtonElement).disabled).toBe(true);
    expect(calls.some((call) => call.key === 'POST /processes')).toBe(false);

    await click('Save process');
    await screen.findByRole('table');
    expect(calls.find((call) => call.key === 'POST /processes')!.body).toMatchObject({
      name: 'CBD',
      calling_days: [1, 2, 3, 4, 5],
      retry_count: 2,
      bot_process_id: 39,
      email_api: { raw_request: raw },
    });
  });

  it('tests the saved API and shows the answer', async () => {
    fakeServer({ ...base, 'POST /processes/1/test-email-api': { ok: false, message: 'Status 500.' } });
    open('/processes/1');
    expect(await screen.findByText('Test passed')).toBeTruthy();
    await click('Test');
    expect((await screen.findByRole('status')).textContent).toBe('Status 500.');
    expect(screen.getByText('Test failed')).toBeTruthy();
  });

  it('warns when a name used by Power Automate changes', async () => {
    fakeServer(base);
    open('/processes/1');
    await type(/^Name/, 'X');
    expect(screen.getByText(/Power Automate sends this name/)).toBeTruthy();
  });
});

describe('CPV Masters', () => {
  it('suggests a type from the field name, each only once', () => {
    expect(guessType('Mobile Number', [])).toBe('MOBILE');
    expect(guessType('Customer Email', [])).toBe('EMAIL');
    expect(guessType('Application Ref', [])).toBe('REFERENCE');
    expect(guessType('Emirates ID', [])).toBe('TEXT');
    expect(guessType('Second Mobile', [{ name: 'Mobile', type: 'MOBILE', masked: false }])).toBe('TEXT');
  });

  it('writes how long ago the last case arrived', () => {
    const now = Date.parse('2026-12-16T12:00:00Z');
    expect(timeAgo('2026-12-16T11:58:00Z', now)).toBe('2 min ago');
    expect(timeAgo('2026-12-16T09:00:00Z', now)).toBe('3 h ago');
    expect(timeAgo('2026-12-14T11:00:00Z', now)).toBe('2 days ago');
  });

  it('lists masters for Admins only', async () => {
    fakeServer(base);
    const page = open('/cpv-masters');
    const row = (await screen.findByRole('rowheader', { name: /ENBD Cards/ })).closest('tr')!;
    expect(row.textContent).toBe(
      'ENBD CardsNo calls: Bot file name is missingNo emails: The process has no Email CPV APIENBD1,2041,01184%140186CasesEdit',
    );
    expect(screen.getByText('1,204 cases received')).toBeTruthy();
    for (const gone of ['Fields', 'Masked', 'Review']) {
      expect(screen.queryByRole('columnheader', { name: gone })).toBeNull();
    }
    page.unmount();

    const calls = fakeServer({
      'GET /auth/state': USER,
      'GET /cases/overview': { start_hour: 9, lanes: [], activity: [] },
    });
    open('/cpv-masters');
    await screen.findByText(/There is nothing here yet/);
    expect(calls.map((call) => call.key)).not.toContain('GET /cpv-masters');
  });

  it('counts the cases received in the chosen dates', async () => {
    const today = dubaiToday();
    const calls = fakeServer({
      ...base,
      [`GET /cpv-masters/counts?date_from=${today}&date_to=${today}`]: {
        masters: [{ master_id: 5, total: 0, verified: 0, pending: 0, today: 0 }],
        total: 0,
      },
    });
    open('/cpv-masters');
    await screen.findByText('1,204 cases received');
    await click('Today');
    expect(await screen.findByText('0 cases received')).toBeTruthy();
    const row = screen.getByRole('rowheader', { name: /ENBD Cards/ }).closest('tr')!;
    expect(within(row).getByText('None')).toBeTruthy();
    expect(row.textContent).not.toContain('%');
    expect(calls.at(-1)!.key).toBe(`GET /cpv-masters/counts?date_from=${today}&date_to=${today}`);
  });

  it('does not count with the dates the wrong way round', async () => {
    const calls = fakeServer({ ...base, 'GET /cpv-masters/counts?date_from=2026-12-20': base['GET /cpv-masters/counts'] });
    open('/cpv-masters');
    await screen.findByText('1,204 cases received');
    fireEvent.change(screen.getByLabelText('From date'), { target: { value: '2026-12-20' } });
    fireEvent.change(screen.getByLabelText('To date'), { target: { value: '2026-12-10' } });
    expect(await screen.findByText('The From date is after the To date.')).toBeTruthy();
    expect(calls.some((call) => call.key.includes('date_to=2026-12-10'))).toBe(false);
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('builds fields, masks them and writes the JSON for Power Automate', async () => {
    const calls = fakeServer({ ...base, 'POST /cpv-masters': { id: 6 } });
    open('/cpv-masters/new?process=2');
    await type(/^Name/, 'EIB Cards');
    await type('New field name', 'Customer Name{Enter}Mobile Number{Enter}Emirates ID{Enter}');
    expect(calls.some((call) => call.key === 'POST /cpv-masters')).toBe(false);
    await type('New field name', 'emirates id{Enter}');
    expect(screen.getByRole('alert').textContent).toContain('already exists');
    await userEvent.clear(screen.getByLabelText('New field name'));

    await userEvent.click(screen.getByLabelText('Mask Emirates ID'));
    expect(screen.getByText('3 fields · 1 masked')).toBeTruthy();
    screen.getByRole('button', { name: /^Move Emirates ID/ }).focus();
    await userEvent.keyboard('{ArrowUp}{ArrowUp}{ArrowUp}');
    expect(Object.keys(JSON.parse(screen.getByLabelText('JSON for Power Automate').textContent!))).toEqual([
      'process',
      'cpv_master',
      'submission_id',
      'Emirates ID',
      'Customer Name',
      'Mobile Number',
    ]);

    await type('Bot campaign ID', '42');
    await type('Bot file name', 'sample (5).csv');
    await userEvent.selectOptions(screen.getByLabelText('Agent code'), 'Emirates ID');
    await click('Save CPV Master');
    await screen.findByRole('table');
    expect(calls.find((call) => call.key === 'POST /cpv-masters')!.body).toEqual({
      process_id: 2,
      name: 'EIB Cards',
      description: '',
      bot_campaign_id: 42,
      bot_file_name: 'sample (5).csv',
      bot_card_name_field: null,
      bot_sales_agent_field: null,
      bot_agent_code_field: 'Emirates ID',
      fields: [
        { name: 'Emirates ID', type: 'TEXT', masked: true },
        { name: 'Customer Name', type: 'CUSTOMER_NAME', masked: false },
        { name: 'Mobile Number', type: 'MOBILE', masked: false },
      ],
    });
  });

  it('changes a master, keeps its process and shows a refusal', async () => {
    const calls = fakeServer({ ...base, 'PUT /cpv-masters/5': new Refusal(400, 'Exactly one field …') });
    open('/cpv-masters/5');
    expect(((await screen.findByLabelText(/^Process/)) as HTMLSelectElement).disabled).toBe(true);
    await type('New field name', 'Product');
    await click('Save CPV Master');
    expect(screen.getByRole('alert').textContent).toContain('not added yet');
    await click('Add field');
    await click('Remove Mobile Number');
    await userEvent.selectOptions(screen.getByLabelText('Type of Product'), 'Reference');
    await click('Save CPV Master');
    expect((await screen.findByRole('alert')).textContent).toContain('Exactly one field');
    // A removed field is no longer used for the call.
    expect(calls.at(-1)!.body).toMatchObject({
      bot_card_name_field: 'Customer Name',
      bot_sales_agent_field: null,
    });
    expect(calls.at(-1)!.body.fields.map((field: { type: string }) => field.type)).toEqual([
      'CUSTOMER_NAME',
      'REFERENCE',
    ]);
  });
});
