import { createRoot } from "react-dom/client";
import App from "./App.jsx";
import "./index.css";

// React takes over the empty <div id="root"> in index.html and draws the <App /> component into it.
createRoot(document.getElementById("root")).render(<App />);
