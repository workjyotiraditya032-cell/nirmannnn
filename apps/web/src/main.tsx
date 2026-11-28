import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "cesium/Build/Cesium/Widgets/widgets.css";
import App from "./App";
import "./styles.css";

(window as unknown as { CESIUM_BASE_URL?: string }).CESIUM_BASE_URL = "/cesium";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>
);
