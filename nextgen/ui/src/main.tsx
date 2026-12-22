import React from "react";
import ReactDOM from "react-dom/client";
import { UnifiedStudio } from "./components/UnifiedStudio";
import "./styles/responsive.css";

const rootEl = document.getElementById("root");
if (rootEl) {
  ReactDOM.createRoot(rootEl).render(
    <React.StrictMode>
      <UnifiedStudio />
    </React.StrictMode>
  );
}
