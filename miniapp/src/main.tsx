import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { Scanner } from "./Scanner";
import { PlatformApp } from "./Platform";
import { isPlatform } from "./api";
import "./styles.css";

// ?platform=1 — пульт владельца платформы (Platform.tsx), ?scan=1 — режим сканера промокодов для админа клуба.
const isScanner = new URLSearchParams(window.location.search).has("scan");

createRoot(document.getElementById("root")!).render(
  <StrictMode>{isPlatform ? <PlatformApp /> : isScanner ? <Scanner /> : <App />}</StrictMode>,
);
