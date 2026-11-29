import { NavLink, Outlet } from "react-router-dom";
import Logo from "../components/Logo.jsx";
import { useApp } from "../state.jsx";
import { ROLE } from "../roles.js";
import { LanguageSwitcher } from "../i18n.jsx";

const Icon = ({ d }) => (
  <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={d} /></svg>
);
const ICONS = {
  post: "M12 5v14M5 12h14",
  mine: "M4 7h16M4 12h16M4 17h10",
  browse: "M3 12s3.5-7 9-7 9 7 9 7-3.5 7-9 7-9-7-9-7zM12 9.5a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5z",
  offers: "M9 11l3 3L22 4M21 12v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11",
  chat: "M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z",
  approvals: "M9 12l2 2 4-4m6 2a9 9 0 1 1-18 0 9 9 0 0 1 18 0z",
  prices: "M4 19V9M10 19V5M16 19v-7M22 19H2",
};

export default function Shell() {
  const { user, signOut } = useApp();
  const isAdmin = user.role === "Admin";
  const t = ROLE[user.role];
  const items = isAdmin
    ? [["approvals", "Buyer approvals"], ["prices", "Mandi rates"]]
    : [["post", t.nav.post], ["mine", t.nav.mine], ["browse", t.nav.browse], ["offers", "Offers"], ["chat", "Messages"], ["prices", "Mandi rates"]];
  return (
    <div className="shell">
      <aside className="side">
        <Logo light />
        <nav aria-label="Main">
          {items.map(([k, label]) => (
            <NavLink key={k} to={`/app/${k}`} className={({ isActive }) => (isActive ? "active" : "")}>
              <Icon d={ICONS[k]} />
              <span>{label}</span>
            </NavLink>
          ))}
        </nav>
        <div className="who">
          <LanguageSwitcher dark />
          <div>
            <strong>{user.name}</strong>
            <span>
              {user.role}
              {user.role === "Buyer" && ` · ${user.verification_status || "unverified"}`}
            </span>
          </div>
          <button className="btn quiet" onClick={signOut}>Log out</button>
        </div>
      </aside>
      <main className="content">
        <Outlet />
      </main>
    </div>
  );
}
