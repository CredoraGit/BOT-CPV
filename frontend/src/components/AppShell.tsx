import { Navigate, Outlet } from 'react-router';

import { useAuth } from '../auth';
import type { Me } from '../auth';
import { PhoneBar, Sidebar } from './Sidebar';
import type { SidebarUser } from './Sidebar';

function sidebarUser(user: Me): SidebarUser {
  const words = user.name.split(/[^\p{L}\p{N}]+/u).filter(Boolean);
  const processes = `${user.process_count} process${user.process_count === 1 ? '' : 'es'}`;
  return {
    name: user.name,
    initials: words.slice(0, 2).map((word) => [...word][0]!.toUpperCase()).join('') || '?',
    roleLabel: user.is_admin ? 'Admin · IT' : `User · ${processes}`,
    isAdmin: user.is_admin,
  };
}

export function AppShell() {
  const auth = useAuth();
  const user = sidebarUser(auth.user);
  return (
    <div className="min-h-screen min-[761px]:flex">
      <Sidebar user={user} onSignOut={auth.signOut} />
      <PhoneBar user={user} onSignOut={auth.signOut} />
      <main className="min-w-0 flex-1 p-4 min-[761px]:px-7 min-[761px]:pt-6 min-[761px]:pb-7">
        <Outlet />
      </main>
    </div>
  );
}

/** Keeps users out of Admin pages. The server checks every request as well. */
export function AdminOnly() {
  return useAuth().user.is_admin ? <Outlet /> : <Navigate to="/dashboard" replace />;
}
