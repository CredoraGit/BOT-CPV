import { Navigate, Route, Routes } from 'react-router';

import { AuthGate } from './auth';
import { AdminOnly, AppShell } from './components/AppShell';
import { ComingPage } from './pages/ComingPage';
import { Users } from './pages/Users';

export function App() {
  return (
    <AuthGate>
      <Routes>
        <Route element={<AppShell />}>
          <Route path="/dashboard" element={<ComingPage title="Dashboard" step={12} />} />
          <Route path="/cpv-masters" element={<ComingPage title="CPV Master" step={4} />} />
          <Route path="/reports" element={<ComingPage title="Reports" step={13} />} />
          <Route element={<AdminOnly />}>
            <Route path="/processes" element={<ComingPage title="Processes" step={4} />} />
            <Route path="/users" element={<Users />} />
          </Route>
          <Route path="*" element={<Navigate to="/dashboard" replace />} />
        </Route>
      </Routes>
    </AuthGate>
  );
}
