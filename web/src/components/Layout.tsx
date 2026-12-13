import React, { useEffect, useState } from "react";
import { NavLink } from "react-router-dom";
import { deleteAllTraces, fetchHealth } from "../api";
import type { HealthResponse } from "../types";

interface LayoutProps {
  children: React.ReactNode;
  onDataReset?: () => void;
}

export const Layout: React.FC<LayoutProps> = ({ children, onDataReset }) => {
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [online, setOnline] = useState<boolean>(true);
  const [resetOpen, setResetOpen] = useState<boolean>(false);
  const [resetting, setResetting] = useState<boolean>(false);

  useEffect(() => {
    let active = true;
    const poll = async () => {
      try {
        const res = await fetchHealth();
        if (active) {
          setHealth(res);
          setOnline(Boolean(res.ok));
        }
      } catch {
        if (active) {
          setOnline(false);
        }
      }
    };
    void poll();
    const timer = window.setInterval(() => {
      void poll();
    }, 10_000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, []);

  const handleReset = async () => {
    setResetting(true);
    try {
      await deleteAllTraces();
      setResetOpen(false);
      if (onDataReset) {
        onDataReset();
      } else {
        window.location.reload();
      }
    } catch {
      setResetOpen(false);
    } finally {
      setResetting(false);
    }
  };

  const diagModeLabel =
    health?.diagnosis_mode === "claude" ? "Diagnosis mode: Claude" : "Diagnosis mode: Heuristic";

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="topbar-left">
          <NavLink to="/" className="brand-link">
            <svg
              className="brand-logo"
              width="28"
              height="28"
              viewBox="0 0 28 28"
              fill="none"
              xmlns="http://www.w3.org/2000/svg"
              aria-hidden="true"
            >
              <rect
                x="2"
                y="2"
                width="24"
                height="24"
                rx="5"
                fill="#0b0f14"
                stroke="#ffb020"
                strokeWidth="2"
              />
              <rect x="6" y="7" width="16" height="9" rx="2" fill="#121923" stroke="#ffb020" strokeOpacity="0.45" />
              <path
                d="M7 12H10.5L12 9.5L14 14.5L16 10.5L17.5 12H21"
                stroke="#ffb020"
                strokeWidth="1.6"
                strokeLinecap="round"
                strokeLinejoin="round"
              />
              <circle cx="9" cy="20.5" r="1.5" fill="#ff4d4f" />
              <rect x="13" y="19.5" width="9" height="2" rx="1" fill="#3a4b61" />
            </svg>
            <div className="brand-text">
              <span className="brand-wordmark">BlackBox</span>
              <span className="brand-tagline">When your agent goes down, BlackBox tells you why.</span>
            </div>
          </NavLink>

          <nav className="main-nav" aria-label="Primary">
            <NavLink to="/" end className={({ isActive }) => (isActive ? "nav-item active" : "nav-item")}>
              Dashboard
            </NavLink>
            <NavLink to="/traces" className={({ isActive }) => (isActive ? "nav-item active" : "nav-item")}>
              Traces
            </NavLink>
            <NavLink to="/compare" className={({ isActive }) => (isActive ? "nav-item active" : "nav-item")}>
              Compare
            </NavLink>
          </nav>
        </div>

        <div className="topbar-right">
          <div className={`health-pill ${online ? "online" : "offline"}`} title={online ? diagModeLabel : "Server unreachable"}>
            <span className="health-dot" />
            <span>{online ? "connected" : "offline"}</span>
            {health && online && (
              <span className="health-mode">{health.diagnosis_mode === "claude" ? "Claude" : "Heuristic"}</span>
            )}
          </div>

          <div className="reset-menu">
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              onClick={() => setResetOpen((prev) => !prev)}
            >
              Reset demo data
            </button>
            {resetOpen && (
              <div className="reset-popover" role="dialog" aria-label="Confirm reset demo data">
                <p>Delete all recorded traces and spans from the local database?</p>
                <div className="reset-actions">
                  <button
                    type="button"
                    className="btn btn-ghost btn-sm"
                    onClick={() => setResetOpen(false)}
                    disabled={resetting}
                  >
                    Cancel
                  </button>
                  <button
                    type="button"
                    className="btn btn-danger btn-sm"
                    onClick={() => void handleReset()}
                    disabled={resetting}
                  >
                    {resetting ? "Clearing..." : "Confirm delete"}
                  </button>
                </div>
              </div>
            )}
          </div>
        </div>
      </header>

      <main className="main-content">{children}</main>
    </div>
  );
};
