import { Navigate, Route, Routes } from "react-router-dom";
import { useApp } from "./state.jsx";
import { LanguageProvider, LanguageSwitcher } from "./i18n.jsx";
import Landing from "./pages/Landing.jsx";
import Auth from "./pages/Auth.jsx";
import Shell from "./pages/Shell.jsx";
import PostListing from "./pages/PostListing.jsx";
import Listings from "./pages/Listings.jsx";
import Prices from "./pages/Prices.jsx";
import Offers from "./pages/Offers.jsx";
import Chat from "./pages/chat.jsx";
import AdminApprovals from "./pages/AdminApprovals.jsx";

function Guard({ allow, children }) {
  const { user } = useApp();
  if (!allow.includes(user?.role)) {
    return <Navigate to={user?.role === "Admin" ? "/app/approvals" : "/app/mine"} replace />;
  }
  return children;
}

export default function App() {
  const { user } = useApp();
  return (
    <LanguageProvider>
      {!user && <LanguageSwitcher floating />}
      <Routes>
        <Route path="/" element={user ? <Navigate to="/app" replace /> : <Landing />} />
        <Route path="/login" element={user ? <Navigate to="/app" replace /> : <Auth mode="login" />} />
        <Route path="/register" element={user ? <Navigate to="/app" replace /> : <Auth mode="register" />} />
        <Route path="/app" element={user ? <Shell /> : <Navigate to="/login" replace />}>
          <Route index element={<Navigate to={user?.role === "Admin" ? "approvals" : "mine"} replace />} />
          <Route path="post" element={<Guard allow={["Farmer", "Buyer"]}><PostListing /></Guard>} />
          <Route path="mine" element={<Guard allow={["Farmer", "Buyer"]}><Listings scope="mine" /></Guard>} />
          <Route path="browse" element={<Guard allow={["Farmer", "Buyer"]}><Listings scope="browse" /></Guard>} />
          <Route path="offers" element={<Guard allow={["Farmer", "Buyer"]}><Offers /></Guard>} />
          <Route path="chat" element={<Guard allow={["Farmer", "Buyer"]}><Chat /></Guard>} />
          <Route path="approvals" element={<Guard allow={["Admin"]}><AdminApprovals /></Guard>} />
          <Route path="prices" element={<Prices />} />
        </Route>
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </LanguageProvider>
  );
}
