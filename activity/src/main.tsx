import ReactDOM from "react-dom/client";
import { App } from "./App";
import { ErrorBoundary } from "./components/ErrorBoundary";
import "./styles.css";

// No StrictMode: its dev-only double-mount constructs the entire 3D casino
// TWICE (two PMREM bakes, two shader warms — seconds of extra startup) and
// churns the floor WebSocket through an open/close/reopen window that can
// strand live sends. Production output was never affected either way.
ReactDOM.createRoot(document.getElementById("root")!).render(
  <ErrorBoundary>
    <App />
  </ErrorBoundary>
);
