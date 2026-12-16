import { Navigate, Route, Routes } from 'react-router';

import { AppShell } from './components/AppShell';
import { ComingPage } from './pages/ComingPage';

export function App() {
  return (
    <Routes>
      <Route element={<AppShell />}>
        <Route path="/dashboard" element={<ComingPage title="Dashboard" step={12} />} />
        <Route path="/cpv-masters" element={<ComingPage title="CPV Master" step={4} />} />
        <Route path="/processes" element={<ComingPage title="Processes" step={4} />} />
        <Route path="/users" element={<ComingPage title="Users" step={3} />} />
        <Route path="/reports" element={<ComingPage title="Reports" step={13} />} />
        <Route path="/login" element={<ComingPage title="Sign in" step={3} />} />
        <Route path="*" element={<Navigate to="/dashboard" replace />} />
      </Route>
    </Routes>
  );
}
