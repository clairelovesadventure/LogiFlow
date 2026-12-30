import { DashboardShell } from "../components/layout/DashboardShell";
import { dashboardDemo } from "../fixtures/dashboard.demo";

export default function Home() {
  return <DashboardShell demo={dashboardDemo} />;
}
