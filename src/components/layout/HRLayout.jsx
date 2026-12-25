import { useState } from 'react';
import { Outlet } from 'react-router-dom';
import Sidebar from './Sidebar';
import { useAuth } from '../../context/AuthContext';

export default function HRLayout() {
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const { activeOrganizationId } = useAuth();

  return (
    <div className="min-h-screen bg-slate-50 flex">
      {/* Sidebar navigation */}
      <Sidebar isOpen={sidebarOpen} onClose={() => setSidebarOpen(false)} />

      {/* Main content wrapper */}
      <div className="flex-1 lg:pl-64 flex flex-col min-w-0">
        <main className="flex-1 p-4 sm:p-6 lg:p-8 max-w-7xl w-full mx-auto">
          <Outlet
            key={activeOrganizationId || 'default-org'}
            context={{ onMenuToggle: () => setSidebarOpen(true), sidebarOpen }}
          />
        </main>
      </div>
    </div>
  );
}
