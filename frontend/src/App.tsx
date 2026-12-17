import { Navigate, Route, Routes } from 'react-router';

import { AuthGate } from './auth';
import { AdminOnly, AppShell } from './components/AppShell';
import { ComingPage } from './pages/ComingPage';
import { Cases } from './pages/Cases';
import { CpvMasterEdit } from './pages/CpvMasterEdit';
import { CpvMasters } from './pages/CpvMasters';
import { Dashboard } from './pages/Dashboard';
import { Processes } from './pages/Processes';
import { ProcessEdit } from './pages/ProcessEdit';
import { TechErrors } from './pages/TechErrors';
import { Users } from './pages/Users';

export function App() {
  return (
    <AuthGate>
      <Routes>
        <Route element={<AppShell />}>
          <Route path="/dashboard" element={<Dashboard />} />
          <Route path="/cpv-masters" element={<CpvMasters />} />
          <Route path="/cpv-masters/:id/cases" element={<Cases />} />
          <Route path="/cpv-masters/:id/cases/:caseId" element={<Cases />} />
          <Route path="/reports" element={<ComingPage title="Reports" step={13} />} />
          <Route element={<AdminOnly />}>
            <Route path="/processes" element={<Processes />} />
            <Route path="/processes/new" element={<ProcessEdit />} />
            <Route path="/processes/:id" element={<ProcessEdit />} />
            <Route path="/cpv-masters/new" element={<CpvMasterEdit />} />
            <Route path="/cpv-masters/:id" element={<CpvMasterEdit />} />
            <Route path="/tech-errors" element={<TechErrors />} />
            <Route path="/users" element={<Users />} />
          </Route>
          <Route path="*" element={<Navigate to="/dashboard" replace />} />
        </Route>
      </Routes>
    </AuthGate>
  );
}
