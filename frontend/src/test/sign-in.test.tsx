import { fireEvent, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';

import { open } from './open';
import { ADMIN, LOGIN, Refusal, fakeServer, step } from './server';

const digit = (n: number) => screen.getByLabelText(`Digit ${n}`) as HTMLInputElement;
const code = () => [1, 2, 3, 4, 5, 6].map((n) => digit(n).value).join('');

describe('sign in', () => {
  it('goes from password to code to the page that was asked for', async () => {
    const calls = fakeServer({
      'GET /auth/state': LOGIN,
      'POST /auth/login': step('MFA'),
      'POST /auth/mfa': ADMIN,
    });
    open('/reports');
    await userEvent.type(await screen.findByLabelText('Email'), 'it@example.com');
    await userEvent.type(screen.getByLabelText('Password'), 'my password 123');
    await userEvent.click(screen.getByRole('button', { name: 'Continue' }));
    await screen.findByRole('heading', { name: "Verify it's you" });
    await userEvent.type(digit(1), '123456');
    await userEvent.keyboard('{Enter}');
    expect(await screen.findByRole('heading', { name: 'Reports' })).toBeTruthy();
    expect(calls.slice(1, 3).map((call) => call.body)).toEqual([
      { email: 'it@example.com', password: 'my password 123' },
      { code: '123456' },
    ]);
    expect(calls.every((call) => call.headers['X-Requested-With'] === 'cpv')).toBe(true);
  });

  it('shows why signing in was refused', async () => {
    fakeServer({ 'GET /auth/state': LOGIN, 'POST /auth/login': new Refusal(400, 'Email or password is incorrect') });
    open('/');
    await userEvent.type(await screen.findByLabelText('Email'), 'it@example.com');
    await userEvent.type(screen.getByLabelText('Password'), 'wrong{Enter}');
    expect((await screen.findByRole('alert')).textContent).toBe('Email or password is incorrect');
  });

  it('handles pasting, correcting and deleting digits', async () => {
    fakeServer({ 'GET /auth/state': step('MFA') });
    open('/');
    await screen.findByLabelText('Digit 1');
    const button = screen.getByRole('button', { name: 'Verify and sign in' }) as HTMLButtonElement;
    fireEvent.change(digit(1), { target: { value: '123 456' } });
    expect(code()).toBe('123456');
    expect(button.disabled).toBe(false);
    await userEvent.click(digit(3));
    await userEvent.keyboard('9');
    expect(code()).toBe('129456');
    await userEvent.keyboard('{Backspace}{Backspace}');
    expect(button.disabled).toBe(true);
    await userEvent.type(digit(1), 'abc');
    expect(code()).toHaveLength(4);
  });

  it('returns to the password when the server ends the attempt', async () => {
    let locked = false;
    fakeServer({
      'GET /auth/state': () => (locked ? LOGIN : step('MFA')),
      'POST /auth/mfa': () => {
        locked = true;
        return new Refusal(400, 'The account is locked');
      },
    });
    open('/');
    fireEvent.change(await screen.findByLabelText('Digit 1'), { target: { value: '111111' } });
    await userEvent.click(screen.getByRole('button', { name: 'Verify and sign in' }));
    expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeTruthy();
    expect(screen.getByRole('alert').textContent).toBe('The account is locked');
  });

  it('sets a new password, then links a phone', async () => {
    const calls = fakeServer({
      'GET /auth/state': step('NEW_PASSWORD'),
      'POST /auth/new-password': step('MFA_SETUP'),
      'POST /auth/mfa-setup': { secret: 'ABCDEFGH2345', uri: 'otpauth://totp/x?secret=ABCDEFGH2345' },
      'POST /auth/mfa-setup/confirm': ADMIN,
    });
    open('/');
    await userEvent.type(await screen.findByLabelText('New password'), 'a long password 1');
    await userEvent.type(screen.getByLabelText('Repeat new password'), 'something else{Enter}');
    expect(screen.getByRole('alert').textContent).toBe('The two passwords are not the same.');
    expect(calls).toHaveLength(1);
    await userEvent.clear(screen.getByLabelText('Repeat new password'));
    await userEvent.type(screen.getByLabelText('Repeat new password'), 'a long password 1{Enter}');

    expect(await screen.findByRole('img', { name: /QR code/ })).toBeTruthy();
    expect(screen.getByText('ABCD EFGH 2345')).toBeTruthy();
    fireEvent.change(digit(1), { target: { value: '654321' } });
    await userEvent.click(screen.getByRole('button', { name: 'Finish and sign in' }));
    expect(await screen.findByRole('heading', { name: 'Dashboard' })).toBeTruthy();
  });

  it('shows the sign-in page when the session has ended', async () => {
    let ended = false;
    fakeServer({
      'GET /auth/state': () => (ended ? LOGIN : ADMIN),
      'GET /users': () => {
        ended = true;
        return new Refusal(401, 'Please sign in again.');
      },
    });
    open('/users');
    await waitFor(() => expect(screen.getByRole('heading', { name: 'Sign in' })).toBeTruthy());
  });
});
