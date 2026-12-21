import { createRoot } from "react-dom/client";
import "./index.css"; // first, so that a component's own CSS can change the shared rules
import App from "./App.jsx";

// React takes over the empty <div id="root"> in index.html and draws the <App /> component into it.
createRoot(document.getElementById("root")).render(<App />);
