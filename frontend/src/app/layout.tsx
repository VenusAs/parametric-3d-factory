import type { Metadata, Viewport } from "next";
import "@fontsource-variable/inter";
import "@fontsource-variable/jetbrains-mono";
import "@fontsource-variable/noto-sans-sc";
import "./globals.css";
import "./review.css";

export const metadata: Metadata = {
  title: "Parametric 3D Factory · 一句话 3D 打印件工厂",
  description: "用自然语言构建参数化实体，验证打印几何，导出 STL 和 STEP。",
};
export const viewport: Viewport = { width: "device-width", initialScale: 1, themeColor: "#101319" };
export default function Layout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="zh-CN">
      <body>{children}</body>
    </html>
  );
}
