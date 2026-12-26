import { EnergyDashboard } from '../components/Dashboard/EnergyDashboard';
import { CostComparison } from '../components/Dashboard/CostComparison';
import { TraceDebugger } from '../components/Dashboard/TraceDebugger';

export function InsightsPage() {
  return <div className="flex-1 overflow-y-auto px-6 py-10">
    <div className="max-w-5xl mx-auto">
      <header className="mb-6"><h1 className="text-xl font-semibold">Insights</h1>
        <p className="text-sm text-[var(--color-text-secondary)]">Explore usage, energy and recent traces.</p></header>
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 mb-4"><EnergyDashboard /><CostComparison /></div>
      <TraceDebugger />
    </div>
  </div>;
}
