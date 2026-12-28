import {
  Clock,
  Compass,
  Disc,
  FolderInput,
  Home,
  Inbox,
  Library,
  ListMusic,
  Mic2,
  Music2,
  Settings,
  Sparkles,
} from "lucide-react";

export type NavSection =
  | "home"
  | "library"
  | "artists"
  | "albums"
  | "recent"
  | "playlists"
  | "discover"
  | "inbox"
  | "unorganized"
  | "assistant"
  | "settings";

interface SidebarProps {
  activeSection: NavSection;
  backendReady: boolean;
  backendError: string | null;
  onSelectSection: (section: NavSection) => void;
}

const NAV_ITEMS: Array<{
  id: NavSection;
  label: string;
  icon: typeof Home;
  ai?: boolean;
}> = [
  { id: "home", label: "Home", icon: Home },
  { id: "library", label: "My Library", icon: Library },
  { id: "artists", label: "Artists", icon: Mic2 },
  { id: "albums", label: "Albums", icon: Disc },
  { id: "recent", label: "Recently Added", icon: Clock },
  { id: "playlists", label: "Playlists", icon: ListMusic },
  { id: "discover", label: "Discover", icon: Compass },
  { id: "inbox", label: "Music Inbox", icon: Inbox },
  { id: "unorganized", label: "Unorganized", icon: FolderInput },
  { id: "assistant", label: "AI Assistant", icon: Sparkles, ai: true },
  { id: "settings", label: "Settings", icon: Settings },
];

export function Sidebar({
  activeSection,
  backendReady,
  backendError,
  onSelectSection,
}: SidebarProps) {
  return (
    <aside className="left-sidebar" aria-label="Primary Navigation">
      <div className="brand-block">
        <div className="brand-icon">
          <Music2 size={18} />
        </div>
        <div>
          <h1>MusicTrail</h1>
          <span>Local-First AI</span>
        </div>
      </div>

      <nav className="nav-list">
        {NAV_ITEMS.map((item) => {
          const Icon = item.icon;
          const isActive = activeSection === item.id;
          return (
            <button
              key={item.id}
              type="button"
              className={`nav-item ${item.ai ? "ai-nav" : ""} ${
                isActive ? "active" : ""
              }`}
              onClick={() => onSelectSection(item.id)}
            >
              <Icon size={16} />
              <span>{item.label}</span>
            </button>
          );
        })}
      </nav>

      <div style={{ paddingTop: 8, borderTop: "1px solid var(--border)" }}>
        <span
          className={`status-pill ${
            backendReady ? "ready" : backendError ? "error" : ""
          }`}
          style={{ width: "100%", justifyContent: "center" }}
        >
          {backendReady
            ? "Backend Ready"
            : backendError
            ? "Backend Error"
            : "Starting Backend..."}
        </span>
      </div>
    </aside>
  );
}
