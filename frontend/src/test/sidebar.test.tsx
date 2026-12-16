import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router';
import { describe, expect, it } from 'vitest';

import { App } from '../App';

const open = (path: string) =>
  render(
    <MemoryRouter initialEntries={[path]}>
      <App />
    </MemoryRouter>,
  );
// The closed phone menu is hidden, so this finds the desktop sidebar only.
const menuLabels = () =>
  within(screen.getByRole('navigation', { name: 'Main' }))
    .getAllByRole('link')
    .map((link) => link.getAttribute('title'))
    .filter(Boolean);

describe('sidebar', () => {
  it('shows every menu item to an admin', () => {
    open('/dashboard');
    expect(menuLabels()).toEqual(['Dashboard', 'CPV Master', 'Process', 'Users', 'Reports']);
  });

  it('hides admin menu items from a user, also after changing page', async () => {
    open('/dashboard?view=user');
    await userEvent.click(screen.getByRole('link', { name: 'Reports' }));
    expect(menuLabels()).toEqual(['Dashboard', 'CPV Master', 'Reports']);
  });

  it('marks the current page', () => {
    open('/reports');
    const current = screen.getAllByRole('link').filter((l) => l.getAttribute('aria-current') === 'page');
    expect(current.map((l) => l.title)).toEqual(['Reports']);
  });

  it('remembers that the menu is pinned', async () => {
    const view = open('/dashboard');
    await userEvent.click(screen.getByRole('button', { name: 'Keep menu open' }));
    view.unmount();
    open('/dashboard');
    expect(screen.getByRole('button', { name: 'Switch to auto-fold' }).getAttribute('aria-pressed')).toBe('true');
  });

  it('opens the phone menu and closes it after choosing a page', async () => {
    open('/dashboard');
    await userEvent.click(screen.getByRole('button', { name: 'Open menu' }));
    const menu = screen.getByRole('dialog', { name: 'Menu' });
    await userEvent.click(within(menu).getByRole('link', { name: /Reports/ }));
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(screen.getByRole('heading', { name: 'Reports' })).toBeTruthy();
  });
});
