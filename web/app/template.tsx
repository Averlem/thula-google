// Re-mounts on every route change, so each view rises into place as you navigate.
export default function Template({ children }: { children: React.ReactNode }) {
  return <div className="page-enter">{children}</div>;
}
