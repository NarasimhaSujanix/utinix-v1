import { BrowserRouter, Route, Routes } from "react-router";
import DataPage from "@/pages/DataPage";
import LayerDetailPage from "@/pages/LayerDetailPage";
import LayersPage from "@/pages/LayersPage";
import LogsPage from "@/pages/LogsPage";
import ModelsPage from "@/pages/ModelsPage";
import OverviewPage from "@/pages/OverviewPage";
import ServicesPage from "@/pages/ServicesPage";
import SpecsPage from "@/pages/SpecsPage";
import TerminalPage from "@/pages/TerminalPage";
import TracePage from "@/pages/TracePage";
import { Empty } from "@/ui";
import { Shell } from "./Shell";

export function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route element={<Shell />}>
          <Route index element={<OverviewPage />} />
          <Route path="layers" element={<LayersPage />} />
          <Route path="layers/:id" element={<LayerDetailPage />} />
          <Route path="services" element={<ServicesPage />} />
          <Route path="models" element={<ModelsPage />} />
          <Route path="terminal" element={<TerminalPage />} />
          <Route path="logs" element={<LogsPage />} />
          <Route path="logs/:name" element={<LogsPage />} />
          <Route path="trace" element={<TracePage />} />
          <Route path="data" element={<DataPage />} />
          <Route path="specs" element={<SpecsPage />} />
          <Route path="specs/doc/*" element={<SpecsPage />} />
          <Route path="*" element={<Empty title="No such page">Use the rail on the left.</Empty>} />
        </Route>
      </Routes>
    </BrowserRouter>
  );
}
