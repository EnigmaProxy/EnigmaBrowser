#!/usr/bin/env node
/**
 * Minimal Node CLI for environments without Python. The full CLI
 * (profiles, proxies, diagnostics) is `enigmabrowser` from the Python package.
 */
import { EnigmaBrowserError } from "./errors.js";
import { defaultInstallation, install, installed, resolveExecutable, verifyInstallation } from "./installer.js";
import { home } from "./paths.js";
import { VERSION } from "./version.js";

const HELP = `enigmabrowser-js ${VERSION} — EnigmaBrowser by EnigmaProxy

Usage:
  enigmabrowser-js install [--version X] [--force]   install the browser
  enigmabrowser-js version [--json]                  show SDK/browser versions
  enigmabrowser-js path                              print the browser executable path
  enigmabrowser-js verify                            verify the installed executable hash
  enigmabrowser-js list                              list installed browsers

Full CLI (profiles, proxies, diagnostics): pip install enigmabrowser
Proxies: https://enigmaproxy.net/?tracking=enigmabrowser`;

async function main(argv: string[]): Promise<number> {
  const [command, ...rest] = argv;
  const flag = (name: string) => rest.includes(name);
  const value = (name: string) => {
    const i = rest.indexOf(name);
    return i >= 0 ? rest[i + 1] : undefined;
  };
  switch (command) {
    case "install": {
      let last = -1;
      const inst = await install({
        version: value("--version"),
        force: flag("--force"),
        progress: (done, total) => {
          if (!total || !process.stderr.isTTY) return;
          const pct = Math.floor((done * 100) / total);
          if (pct !== last) process.stderr.write(`\rdownloading… ${(last = pct)}%`);
        },
      });
      if (process.stderr.isTTY) process.stderr.write("\n");
      console.log(`Installed ${inst.source} ${inst.version} (${inst.platform})\n  executable: ${inst.executable_path}`);
      return 0;
    }
    case "version": {
      const inst = defaultInstallation();
      const data = { sdk: VERSION, home: home(), browser: inst ?? null };
      if (flag("--json")) console.log(JSON.stringify(data, null, 2));
      else console.log(`EnigmaBrowser JS SDK ${VERSION}\nhome: ${data.home}\nbrowser: ${inst ? `${inst.version} at ${inst.executable_path}` : "not installed"}`);
      return 0;
    }
    case "path":
      console.log(await resolveExecutable({ autoInstall: false }));
      return 0;
    case "verify": {
      const inst = defaultInstallation();
      if (!inst) throw new EnigmaBrowserError("no managed browser installed");
      await verifyInstallation(inst);
      console.log(`OK: ${inst.executable_path} matches its install record`);
      return 0;
    }
    case "list":
      for (const inst of installed()) console.log(`${inst.version}\t${inst.source}\t${inst.platform}`);
      return 0;
    case undefined:
    case "help":
    case "--help":
    case "-h":
      console.log(HELP);
      return command === undefined ? 2 : 0;
    default:
      console.error(`unknown command ${command}\n\n${HELP}`);
      return 2;
  }
}

main(process.argv.slice(2)).then(
  (code) => process.exit(code),
  (err) => {
    if (err instanceof EnigmaBrowserError) {
      console.error(`error: ${err.message}${err.hint ? `\nhint: ${err.hint}` : ""}`);
      process.exit(3);
    }
    console.error(err);
    process.exit(1);
  },
);
