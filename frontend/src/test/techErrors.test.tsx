import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';

import { open } from './open';
import { ADMIN, Refusal, USER, fakeServer } from './server';

const PAGE = {
  total: 12,
  groups: [
    { process_id: 1, process_name: 'ENBD', api: 'BOT', api_name: 'Bot call', count: 11, maybe_contacted: 3 },
    { process_id: 2, process_name: 'EIB', api: 'DNC', api_name: 'DNC check', count: 1, maybe_contacted: 0 },
  ],
  cases: [
    {
      id: 10007,
      master_id: 1,
      number: 'CPV-10007',
      process_name: 'ENBD',
      master_name: 'ENBD Cards',
      reason: 'No clear answer from the calling system',
      failed_since: new Date().toISOString(),
      maybe_contacted: true,
      result_arrived_late: false,
    },
  ],
  alerts_ready: false,
};
const EMPTY = { total: 0, groups: [], cases: [], alerts_ready: true };
const click = async (name: string) => userEvent.click(await screen.findByRole('button', { name }));

describe('Tech errors', () => {
  it('re-initiates all cases of one process and step after a warning', async () => {
    let page: unknown = PAGE;
    const calls = fakeServer({
      'GET /auth/state': ADMIN,
      'GET /tech-errors': () => page,
      'POST /tech-errors/restart': () => {
        page = EMPTY;
        return { restarted: 11 };
      },
    });
    open('/tech-errors');
    expect(await screen.findByText(/Alert emails to IT are not set up/)).toBeTruthy();
    await click('Re-initiate all: ENBD, Bot call');
    const dialog = screen.getByRole('dialog', { name: 'Re-initiate 11 cases?' });
    expect(dialog.textContent).toContain('3 customers may already have been contacted');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Re-initiate' }));
    expect(await screen.findByText('11 cases re-initiated.')).toBeTruthy();
    expect(await screen.findByText('There are no tech errors.')).toBeTruthy();
    expect(calls.find((call) => call.key.startsWith('POST'))!.body).toEqual({ process_id: 1, api: 'BOT' });
  });

  it('shows why a single case could not be re-initiated', async () => {
    fakeServer({
      'GET /auth/state': ADMIN,
      'GET /tech-errors': PAGE,
      'POST /tech-errors/cases/10007/restart': new Refusal(400, 'This case is no longer a tech error.'),
    });
    open('/tech-errors');
    await click('Re-initiate CPV-10007');
    await click('Re-initiate');
    expect((await screen.findByRole('alert')).textContent).toContain('no longer a tech error');
    await click('Cancel');
    expect(screen.queryByRole('dialog')).toBeNull();
  });

  it('is announced on the CPV Master page', async () => {
    fakeServer({ 'GET /auth/state': ADMIN, 'GET /cpv-masters': { masters: [], processes: [], tech_errors: 1 } });
    open('/cpv-masters');
    expect((await screen.findByRole('link', { name: 'Tech errors' })).getAttribute('href')).toBe('/tech-errors');
    expect(screen.getByText('1 case')).toBeTruthy();
  });

  it('is not open to a normal user', async () => {
    const calls = fakeServer({ 'GET /auth/state': USER });
    open('/tech-errors');
    expect(await screen.findByRole('heading', { name: 'Dashboard' })).toBeTruthy();
    expect(calls.some((call) => call.key.includes('tech-errors'))).toBe(false);
  });
});
