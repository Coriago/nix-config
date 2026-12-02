import assert from "node:assert/strict";
import { homedir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";

const { default: register } = await import(pathToFileURL(process.argv[2]));
delete process.env.PI_PLAYWRIGHT_MCP;
assert.throws(() => register({}), /mypi wrapper/);
process.env.PI_PLAYWRIGHT_MCP = "/nix/store/test/bin/playwright-mcp";
for (const configHome of [undefined, "", "/tmp/config with spaces"]) {
  if (configHome === undefined) delete process.env.XDG_CONFIG_HOME;
  else process.env.XDG_CONFIG_HOME = configHome;
  const registrations = [];
  register({ registerMcpServer: (name, config) => registrations.push({ name, config }) });
  assert.equal(registrations.length, 1);
  const { name, config } = registrations[0];
  assert.equal(name, "playwright-extension");
  assert.equal(config.command, process.env.PI_PLAYWRIGHT_MCP);
  assert.equal(config.exposure, "codemode");
  assert.deepEqual(config.env, {
    PLAYWRIGHT_MCP_BROWSER: "chrome",
    PLAYWRIGHT_MCP_ISOLATED: "0",
    PLAYWRIGHT_MCP_USER_DATA_DIR: join(configHome || join(homedir(), ".config"), "BraveSoftware", "Brave-Browser"),
  });
  assert.equal(config.env.PLAYWRIGHT_MCP_EXTENSION_TOKEN, undefined);
}
console.log("Playwright registration passed: packaged server, Brave profile, non-isolated extension connection, and interactive approval.");
