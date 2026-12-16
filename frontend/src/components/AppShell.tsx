import { useState } from 'react';
import { Outlet, useSearchParams } from 'react-router';

import { PhoneBar, Sidebar } from './Sidebar';
import type { SidebarUser } from './Sidebar';

// TEMPORARY until sign-in is built in step 3. The server will then decide who the user is.
// Add ?view=user to the address to preview the menu of a normal user.
const PREVIEW_ADMIN: SidebarUser = {
  name: 'Preview admin',
  initials: 'PA',
  roleLabel: 'Admin · IT',
  isAdmin: true,
};
const PREVIEW_USER: SidebarUser = {
  name: 'Preview user',
  initials: 'PU',
  roleLabel: 'User · 2 processes',
  isAdmin: false,
};

export function AppShell() {
  const [params] = useSearchParams();
  // Read once, so the preview stays the same while moving between pages.
  const [user] = useState(() => (params.get('view') === 'user' ? PREVIEW_USER : PREVIEW_ADMIN));

  return (
    <div className="min-h-screen min-[761px]:flex">
      <Sidebar user={user} />
      <PhoneBar user={user} />
      <main className="min-w-0 flex-1 p-4 min-[761px]:px-7 min-[761px]:pt-6 min-[761px]:pb-7">
        <Outlet />
      </main>
    </div>
  );
}
