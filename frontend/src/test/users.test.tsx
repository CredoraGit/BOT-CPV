import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';

import { open } from './open';
import { ADMIN, Refusal, fakeServer } from './server';

const user = (id: number, name: string, values = {}) => ({
  id,
  name,
  email: `user${id}@example.com`,
  description: '',
  role: 'USER',
  is_active: true,
  mfa_enabled: true,
  locked_until: null,
  access: [],
  ...values,
});
const PAGE = {
  processes: [
    { id: 10, name: 'ENBD' },
    { id: 11, name: 'RAK' },
  ],
  users: [
    user(1, 'IT Lead', { role: 'ADMIN' }),
    user(2, 'Cards QA', {
      access: [
        { process_id: 10, process_name: 'ENBD', can_view_masked: false },
        { process_id: 11, process_name: 'RAK', can_view_masked: true },
      ],
    }),
    user(3, 'New Person', { mfa_enabled: false }),
    user(4, 'Old Person', { is_active: false }),
  ],
};
const base = { 'GET /auth/state': ADMIN, 'GET /users': PAGE };
const row = async (name: string) => (await screen.findByRole('rowheader', { name: new RegExp(name) })).closest('tr')!;
const edit = async (name: string) => userEvent.click(await screen.findByRole('button', { name: `Edit ${name}` }));
const click = (name: string) => userEvent.click(screen.getByRole('button', { name }));

describe('users', () => {
  it('shows role, processes, unmasked rights and status', async () => {
    fakeServer(base);
    open('/users');
    expect((await row('IT Lead')).textContent).toContain('All processes');
    expect((await row('Cards QA')).textContent).toContain('ENBD, RAKRAK unmasked');
    expect((await row('New Person')).textContent).toContain('Pending setup');
    expect((await row('Old Person')).textContent).toContain('Disabled');
  });

  it('creates a user and shows the temporary password until it is confirmed', async () => {
    const calls = fakeServer({
      ...base,
      'POST /users/temporary-password': { temporary_password: 'Kq7m-R2vT-x9pW-c4Zh' },
      'POST /users': undefined,
    });
    open('/users');
    await screen.findByRole('table');
    await click('Create user');
    const form = within(screen.getByRole('complementary', { name: 'Create user' }));
    await userEvent.type(form.getByLabelText(/Name/), 'Loans QA');
    await userEvent.type(form.getByLabelText(/Email/), 'loans@example.com');
    const unmask = form.getByRole('switch', { name: 'View masked data for RAK' }) as HTMLButtonElement;
    expect(unmask.disabled).toBe(true);
    await userEvent.click(form.getByLabelText('ENBD'));
    await userEvent.click(form.getByLabelText('RAK'));
    await userEvent.click(unmask);
    await userEvent.click(form.getByRole('button', { name: 'Create user' }));

    const dialog = within(await screen.findByRole('dialog', { name: 'User created' }));
    expect((dialog.getByLabelText('Temporary password') as HTMLInputElement).value).toBe('Kq7m-R2vT-x9pW-c4Zh');
    expect(calls.find((call) => call.key === 'POST /users')!.body).toEqual({
      name: 'Loans QA',
      email: 'loans@example.com',
      description: '',
      role: 'USER',
      temporary_password: 'Kq7m-R2vT-x9pW-c4Zh',
      access: [
        { process_id: 10, can_view_masked: false },
        { process_id: 11, can_view_masked: true },
      ],
    });
    await userEvent.click(dialog.getByRole('button', { name: 'Done' }));
    expect(screen.queryByRole('complementary')).toBeNull();
  });

  it('keeps the form open when the server refuses a change', async () => {
    fakeServer({ ...base, 'PUT /users/2': new Refusal(400, 'Another user already has this email.') });
    open('/users');
    await edit('Cards QA');
    await click('Save changes');
    expect((await screen.findByRole('alert')).textContent).toBe('Another user already has this email.');
  });

  it('asks before disabling a user', async () => {
    const calls = fakeServer({ ...base, 'POST /users/2/disable': undefined });
    open('/users');
    await edit('Cards QA');
    await click('Disable user');
    const dialog = screen.getByRole('dialog', { name: 'Disable this user?' });
    expect(calls.some((call) => call.key.includes('disable'))).toBe(false);
    await userEvent.click(within(dialog).getByRole('button', { name: 'Disable user' }));
    expect(calls.some((call) => call.key === 'POST /users/2/disable')).toBe(true);
    expect(screen.queryByRole('dialog')).toBeNull();
  });

  it('shows the new password after a reset', async () => {
    fakeServer({ ...base, 'POST /users/2/reset-password': { temporary_password: 'abcd-efgh' } });
    open('/users');
    await edit('Cards QA');
    await click('Reset password');
    await userEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Reset password' }));
    const dialog = within(await screen.findByRole('dialog', { name: 'Password reset' }));
    expect((dialog.getByLabelText('Temporary password') as HTMLInputElement).value).toBe('abcd-efgh');
  });

  it('does not offer admins actions on their own account', async () => {
    fakeServer(base);
    open('/users');
    await edit('IT Lead');
    expect(screen.queryByRole('region', { name: 'Account' })).toBeNull();
    expect((screen.getByRole('button', { name: 'User' }) as HTMLButtonElement).disabled).toBe(true);
  });
});
