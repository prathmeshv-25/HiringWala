import { Outlet } from 'react-router-dom';
import CandidateNav from './CandidateNav';

export default function CandidateLayout() {
  return (
    <div className="min-h-screen bg-slate-50 flex flex-col pb-16 md:pb-0">
      {/* Top navbar */}
      <CandidateNav />

      {/* Main page content */}
      <main className="flex-1 max-w-7xl w-full mx-auto p-4 sm:p-6 lg:p-8">
        <Outlet />
      </main>
    </div>
  );
}
