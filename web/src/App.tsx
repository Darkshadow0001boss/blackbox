import React, { useState } from "react";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { Layout } from "./components/Layout";
import { Compare } from "./pages/Compare";
import { Dashboard } from "./pages/Dashboard";
import { TraceView } from "./pages/TraceView";
import { Traces } from "./pages/Traces";

export const App: React.FC = () => {
  const [resetEpoch, setResetEpoch] = useState(0);

  return (
    <BrowserRouter>
      <Layout onDataReset={() => setResetEpoch((n) => n + 1)}>
        <Routes key={resetEpoch}>
          <Route path="/" element={<Dashboard />} />
          <Route path="/traces" element={<Traces />} />
          <Route path="/traces/:id" element={<TraceView />} />
          <Route path="/compare" element={<Compare />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </Layout>
    </BrowserRouter>
  );
};

export default App;
