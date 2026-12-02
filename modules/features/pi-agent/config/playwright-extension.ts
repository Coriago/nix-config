import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { homedir } from "node:os";
import { join } from "node:path";

export default function (pi: ExtensionAPI) {
  const command = process.env.PI_PLAYWRIGHT_MCP;
  if (!command) throw new Error("Launch Pi through the mypi wrapper");

  const configHome = process.env.XDG_CONFIG_HOME || join(homedir(), ".config");
  pi.registerMcpServer("playwright-extension", {
    command,
    env: {
      // nixpkgs defaults to isolated Chromium unless a profile is supplied.
      // Set these before its wrapper runs: CLI arguments alone do not suppress
      // that wrapper's automatic PLAYWRIGHT_MCP_ISOLATED=1 default.
      PLAYWRIGHT_MCP_BROWSER: "chrome",
      PLAYWRIGHT_MCP_ISOLATED: "0",
      PLAYWRIGHT_MCP_USER_DATA_DIR: join(configHome, "BraveSoftware", "Brave-Browser"),
    },
    exposure: "codemode",
    description: "Control the user's existing Brave tabs through the Playwright extension. Use for personal browsing, not the separate headless Chrome browser. Requires user connection approval; never bypass it or submit applications or payments without approval.",
  });
}
