import { Route, Routes } from "react-router-dom";
import { Layout } from "./components/Layout";
import { DatasetProvider } from "./state/DatasetContext";
import { OverviewPage } from "./pages/Overview";
import { AuctionDataPage } from "./pages/AuctionData";
import { InventoryPage } from "./pages/Inventory";
import { SimulatorPage } from "./pages/Simulator";
import { ModelLabPage } from "./pages/ModelLab";
import { ExperimentsPage } from "./pages/Experiments";
import { ApiPage } from "./pages/ApiIntegration";

export function App() {
  return (
    <DatasetProvider>
      <Routes>
        <Route element={<Layout />}>
          <Route index element={<OverviewPage />} />
          <Route path="data" element={<AuctionDataPage />} />
          <Route path="inventory" element={<InventoryPage />} />
          <Route path="simulator" element={<SimulatorPage />} />
          <Route path="models" element={<ModelLabPage />} />
          <Route path="experiments" element={<ExperimentsPage />} />
          <Route path="integration" element={<ApiPage />} />
        </Route>
      </Routes>
    </DatasetProvider>
  );
}
