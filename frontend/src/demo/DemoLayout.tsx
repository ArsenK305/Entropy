import type { ReactNode } from "react";
import { isDemoPage, resetDemoScenario } from "../demo-mode";
import "./demo.css";

export function DemoLayout({ children }: { children: ReactNode }) {
  if (!isDemoPage()) return <>{children}</>;
  return <div className="entropy-demo-layout">
    <aside className="entropy-demo-banner" aria-label="Публичное демо Entropy">
      <span><strong>Демо Entropy</strong><span className="entropy-demo-detail"> · Вымышленные данные · без вызовов модели</span></span>
      <nav aria-label="Управление демо">
        <button type="button" onClick={resetDemoScenario}>Сбросить сценарий</button>
        <a href="/">Вернуться ко входу</a>
      </nav>
    </aside>
    <div className="entropy-demo-content">{children}</div>
  </div>;
}
