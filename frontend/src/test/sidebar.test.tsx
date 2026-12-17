import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';

import { open } from './open';
import { ADMIN, LOGIN, USER, fakeServer } from './server';

// The closed phone menu is hidden, so this finds the desktop sidebar only.
const menu = () => screen.findByRole('navigation', { name: 'Main' });
const menuLabels = async () =>
  within(await menu())
    .getAllByRole('link')
    .map((link) => link.getAttribute('title'));

describe('sidebar', () => {
  it('shows every menu item to an admin', async () => {
    fakeServer({ 'GET /auth/state': ADMIN });
    open('/dashboard');
    expect(await menuLabels()).toEqual(['Dashboard', 'CPV Master', 'Process', 'Users', 'Reports']);
  });

  it('hides admin menu items from a user and shows who is signed in', async () => {
    fakeServer({ 'GET /auth/state': USER });
    open('/dashboard');
    expect(await menuLabels()).toEqual(['Dashboard', 'CPV Master', 'Reports']);
    expect(within(await menu()).getByText('QM')).toBeTruthy();
    expect(within(await menu()).getByText('User · 2 processes')).toBeTruthy();
  });

  it('sends a user who types an admin address back to the dashboard', async () => {
    const calls = fakeServer({ 'GET /auth/state': USER });
    open('/users');
    expect(await screen.findByRole('heading', { name: 'Dashboard' })).toBeTruthy();
    expect(calls.map((call) => call.key)).toEqual(['GET /auth/state', 'GET /dashboard?range=today']);
  });

  it('marks the current page', async () => {
    fakeServer({ 'GET /auth/state': ADMIN });
    open('/reports');
    const links = within(await menu()).getAllByRole('link');
    const current = links.filter((link) => link.getAttribute('aria-current') === 'page');
    expect(current.map((link) => link.title)).toEqual(['Reports']);
  });

  it('remembers that the menu is pinned', async () => {
    fakeServer({ 'GET /auth/state': ADMIN });
    const view = open('/dashboard');
    await userEvent.click(await screen.findByRole('button', { name: 'Keep menu open' }));
    view.unmount();
    open('/dashboard');
    const button = await screen.findByRole('button', { name: 'Switch to auto-fold' });
    expect(button.getAttribute('aria-pressed')).toBe('true');
  });

  it('opens the phone menu and closes it after choosing a page', async () => {
    fakeServer({ 'GET /auth/state': ADMIN });
    open('/dashboard');
    await userEvent.click(await screen.findByRole('button', { name: 'Open menu' }));
    const dialog = screen.getByRole('dialog', { name: 'Menu' });
    await userEvent.click(within(dialog).getByRole('link', { name: /Reports/ }));
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(screen.getByRole('heading', { name: 'Reports' })).toBeTruthy();
  });

  it('signs out', async () => {
    fakeServer({ 'GET /auth/state': ADMIN, 'POST /auth/logout': LOGIN });
    open('/dashboard');
    await userEvent.click(await screen.findByRole('button', { name: 'Sign out' }));
    expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeTruthy();
  });
});
