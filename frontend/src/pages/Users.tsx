import { useCallback, useEffect, useState } from 'react';

import { api, errorMessage } from '../api';
import { PlusIcon } from '../components/icons';
import { Badge, Button, ErrorNote } from '../components/ui';
import { UserDrawer } from './UserDrawer';
import './users.css';

export type Role = 'ADMIN' | 'USER';

export interface Process {
  id: number;
  name: string;
}

export interface User {
  id: number;
  name: string;
  email: string;
  description: string;
  role: Role;
  is_active: boolean;
  mfa_enabled: boolean;
  locked_until: string | null;
  access: { process_id: number; process_name: string; can_view_masked: boolean }[];
}

interface Page {
  users: User[];
  processes: Process[];
}

export function Users() {
  const [page, setPage] = useState<Page | null>(null);
  const [error, setError] = useState('');
  const [open, setOpen] = useState<number | 'new' | null>(null);

  const load = useCallback(async () => {
    try {
      setPage(await api<Page>('GET', '/users'));
      setError('');
    } catch (problem) {
      setError(errorMessage(problem));
    }
  }, []);
  useEffect(() => void load(), [load]);

  const selected = page?.users.find((user) => user.id === open) ?? null;
  return (
    <div className="flex flex-col gap-6 min-[761px]:px-1 min-[761px]:pt-2">
      <title>Users — Credora CPV</title>
      <header className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="page-title tracking-[1px]">Users</h1>
          <p className="mt-1 text-ink-muted">
            Users see only their assigned processes and those processes&apos; CPV Master data. Admin menus are hidden
            from them.
          </p>
        </div>
        <Button onClick={() => setOpen('new')} disabled={!page}>
          <PlusIcon />
          Create user
        </Button>
      </header>
      {error && <ErrorNote>{error}</ErrorNote>}
      {page && (
        <div className="flex flex-wrap items-start gap-6">
          <section className="card rise min-w-0 flex-[3_1_560px] overflow-x-auto">
            <UserTable users={page.users} onEdit={setOpen} />
          </section>
          {(open === 'new' || selected) && (
            <UserDrawer
              key={open}
              user={selected}
              processes={page.processes}
              onClose={() => setOpen(null)}
              onChanged={load}
            />
          )}
        </div>
      )}
    </div>
  );
}

function UserTable({ users, onEdit }: { users: User[]; onEdit: (id: number) => void }) {
  return (
    <table className="data-table min-w-[640px]">
      <thead>
        <tr>
          <th scope="col" className="w-[30%]">
            User
          </th>
          <th scope="col" className="w-[12%]">
            Role
          </th>
          <th scope="col" className="w-[30%]">
            Processes
          </th>
          <th scope="col" className="w-[14%]">
            MFA
          </th>
          <th scope="col" className="w-[14%] text-right">
            Actions
          </th>
        </tr>
      </thead>
      <tbody>
        {users.map((user) => (
          <tr key={user.id}>
            <th scope="row" className="font-normal">
              <div className="flex flex-wrap items-center gap-2 font-semibold">
                {user.name}
                {!user.is_active && <Badge tone="danger">Disabled</Badge>}
                {user.is_active && user.locked_until && <Badge tone="warning">Locked</Badge>}
              </div>
              <div className="text-xs break-all text-ink-muted">{user.email}</div>
            </th>
            <td>
              {user.role === 'ADMIN' ? <Badge tone="brand">Admin</Badge> : <Badge tone="neutral">User</Badge>}
            </td>
            <td>
              <ProcessList user={user} />
            </td>
            <td>
              {user.mfa_enabled ? <Badge tone="success">Enabled</Badge> : <Badge tone="warning">Pending setup</Badge>}
            </td>
            <td className="text-right">
              <button type="button" className="text-link" aria-label={`Edit ${user.name}`} onClick={() => onEdit(user.id)}>
                Edit
              </button>
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function ProcessList({ user }: { user: User }) {
  if (user.role === 'ADMIN') return <span className="text-ink-muted">All processes</span>;
  if (user.access.length === 0) return <span className="text-ink-muted">None</span>;
  const unmasked = user.access.filter((access) => access.can_view_masked);
  return (
    <>
      {user.access.map((access) => access.process_name).join(', ')}
      {unmasked.length > 0 && (
        <span className="ml-1.5 inline-block rounded-pill bg-brand-soft px-2 text-[11px] font-semibold text-brand">
          {unmasked.map((access) => access.process_name).join(', ')} unmasked
        </span>
      )}
    </>
  );
}
