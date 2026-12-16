import { useRef, useState } from 'react';
import type { ReactNode } from 'react';
import { NavLink } from 'react-router';

import logo from '../assets/credora-logo-white.svg';
import {
  CloseIcon,
  CpvIcon,
  DashboardIcon,
  FoldIcon,
  MenuIcon,
  PinIcon,
  ProcessIcon,
  ReportsIcon,
  SignOutIcon,
  UnfoldIcon,
  UsersIcon,
} from './icons';
import './sidebar.css';

export interface SidebarUser {
  name: string;
  initials: string;
  roleLabel: string;
  isAdmin: boolean;
}

const NAV_ITEMS = [
  { to: '/dashboard', label: 'Dashboard', icon: DashboardIcon, adminOnly: false },
  { to: '/cpv-masters', label: 'CPV Master', icon: CpvIcon, adminOnly: false },
  { to: '/processes', label: 'Process', icon: ProcessIcon, adminOnly: true },
  { to: '/users', label: 'Users', icon: UsersIcon, adminOnly: true },
  { to: '/reports', label: 'Reports', icon: ReportsIcon, adminOnly: false },
];

const PIN_KEY = 'credora.sidebar.pinned';

// Browser storage can be blocked; the menu then simply starts folded.
function readPinned(): boolean {
  try {
    return localStorage.getItem(PIN_KEY) === '1';
  } catch {
    return false;
  }
}
function savePinned(pinned: boolean) {
  try {
    localStorage.setItem(PIN_KEY, pinned ? '1' : '0');
  } catch {
    /* not saved */
  }
}

interface MenuProps {
  user: SidebarUser;
  onSignOut: () => Promise<void>;
  open: boolean;
  headerButton: ReactNode;
  foldedButton?: ReactNode;
  onNavigate?: () => void;
}

function Menu({ user, onSignOut, open, headerButton, foldedButton, onNavigate }: MenuProps) {
  return (
    <nav className={`sidebar ${open ? 'is-open' : ''}`} aria-label="Main">
      <div className="relative min-h-[76px] pt-1 pb-2">
        {foldedButton}
        <div className="flex items-start justify-between gap-2">
          <div className="logo">
            <img src={logo} alt="Credora Financing Brokers L.L.C." width={132} height={37} className="block max-w-none" />
          </div>
          {headerButton}
        </div>
        <div className="txt mt-2.5 text-[11px] leading-[14px] tracking-[1.2px] uppercase">
          Automated CPV platform
        </div>
      </div>

      <div className="flex flex-1 flex-col gap-1">
        {NAV_ITEMS.filter((item) => user.isAdmin || !item.adminOnly).map((item) => (
          <NavLink key={item.to} to={item.to} className="nav-item" title={item.label} onClick={onNavigate}>
            <item.icon />
            <span className="txt">{item.label}</span>
            {item.adminOnly && (
              <span className="txt ml-auto rounded-pill bg-white/14 px-2 text-[10px] leading-4 tracking-[.6px] text-white uppercase">
                Admin
              </span>
            )}
          </NavLink>
        ))}
      </div>

      <div className="flex items-center gap-2.5 rounded-pill bg-brand-hover p-0.5">
        <div className="flex size-9 flex-none items-center justify-center rounded-pill bg-brand-soft font-display text-sm font-semibold text-brand">
          {user.initials}
        </div>
        <div className="txt min-w-0 flex-1">
          <div className="truncate text-[13px] leading-[18px] font-semibold text-white">{user.name}</div>
          <div className="text-xs leading-4">{user.roleLabel}</div>
        </div>
        <button
          type="button"
          className="txt flex cursor-pointer py-1.5 pr-2.5 pl-1.5"
          aria-label="Sign out"
          onClick={() => void onSignOut()}
        >
          <SignOutIcon />
        </button>
      </div>
    </nav>
  );
}

type BarProps = Pick<MenuProps, 'user' | 'onSignOut'>;

export function Sidebar({ user, onSignOut }: BarProps) {
  const [pinned, setPinned] = useState(readPinned);
  const togglePin = () => {
    savePinned(!pinned);
    setPinned(!pinned);
  };
  const pinLabel = pinned ? 'Switch to auto-fold' : 'Keep menu open';

  return (
    <div className={`sidebar-space ${pinned ? 'is-pinned' : ''}`}>
      <Menu
        user={user}
        onSignOut={onSignOut}
        open={pinned}
        headerButton={
          <button
            type="button"
            className="txt round-button size-[34px]"
            onClick={togglePin}
            aria-pressed={pinned}
            aria-label={pinLabel}
            title={pinLabel}
          >
            {pinned ? <FoldIcon /> : <PinIcon />}
          </button>
        }
        foldedButton={
          // Visual hint while folded. Keyboard and screen readers use the pin button instead.
          <button
            type="button"
            className="fold-only round-button absolute top-1 left-0 size-10"
            onClick={togglePin}
            tabIndex={-1}
            aria-hidden="true"
          >
            <UnfoldIcon />
          </button>
        }
      />
    </div>
  );
}

/** Top bar shown instead of the sidebar on screens up to 760px wide. */
export function PhoneBar({ user, onSignOut }: BarProps) {
  const dialog = useRef<HTMLDialogElement>(null);
  const close = () => dialog.current?.close();

  return (
    <div className="phone-bar">
      <img src={logo} alt="Credora Financing Brokers L.L.C." width={110} height={31} className="block" />
      <button
        type="button"
        className="round-button size-10"
        aria-label="Open menu"
        aria-haspopup="dialog"
        onClick={() => dialog.current?.showModal()}
      >
        <MenuIcon />
      </button>
      <dialog
        ref={dialog}
        className="phone-menu"
        aria-label="Menu"
        onClick={(event) => event.target === dialog.current && close()}
      >
        <Menu
          user={user}
          onSignOut={onSignOut}
          open
          onNavigate={close}
          headerButton={
            <button type="button" className="round-button size-[34px]" aria-label="Close menu" onClick={close}>
              <CloseIcon />
            </button>
          }
        />
      </dialog>
    </div>
  );
}
