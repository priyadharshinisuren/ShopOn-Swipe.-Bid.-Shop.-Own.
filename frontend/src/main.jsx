import React from "react";
import { createRoot } from "react-dom/client";
import App from "./App.jsx";
import "./styles.css";

class Boundary extends React.Component {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  componentDidCatch(e) { console.error(e); }
  render() {
    return this.state.failed
      ? <div style={{ padding: 24, fontFamily: "sans-serif" }}><h2>Something went wrong</h2><button onClick={() => location.reload()}>Reload</button></div>
      : this.props.children;
  }
}
createRoot(document.getElementById("root")).render(<Boundary><App /></Boundary>);

setTimeout(() => {
  const el = document.getElementById("splash");
  el?.classList.add("hide");
  setTimeout(() => el?.remove(), 450);
}, 1100);
