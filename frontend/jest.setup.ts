import "@testing-library/jest-dom";

// Polyfill ResizeObserver for Recharts ResponsiveContainer in JSDOM tests.
class ResizeObserverMock {
  observe() {}
  unobserve() {}
  disconnect() {}
}

if (typeof window !== "undefined" && !window.ResizeObserver) {
  window.ResizeObserver = ResizeObserverMock;
}
