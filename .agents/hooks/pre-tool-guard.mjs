import fs from "node:fs";

function allow() {
  process.stdout.write(JSON.stringify({ decision: "allow" }));
  process.exit(0);
}

function deny(reason) {
  process.stdout.write(JSON.stringify({ decision: "deny", reason }));
  process.exit(0);
}

function normalizePath(value) {
  return String(value || "").replace(/\\/g, "/");
}

function isEnginePath(value) {
  const norm = normalizePath(value);
  return /(^|\/)backend\/app\/engine(\/|$)/i.test(norm);
}

function checkCommand(cmd) {
  const text = String(cmd || "");
  if (!text.trim()) return null;

  if (/\brm\s+(?:-[a-zA-Z]*r[a-zA-Z]*f|-[a-zA-Z]*f[a-zA-Z]*r|-r\s+-f|-f\s+-r|--recursive\s+--force|--force\s+--recursive)\b/i.test(text)) {
    return "Blocked destructive command: rm -rf is denied by Kairo safety guard.";
  }

  if (/\bRemove-Item\b/i.test(text) && /\s-Recurse\b/i.test(text) && /\s-Force\b/i.test(text)) {
    return "Blocked destructive command: Remove-Item -Recurse -Force is denied by Kairo safety guard.";
  }

  if (/\bDROP\s+(TABLE|DATABASE|SCHEMA)\b/i.test(text) || /\bTRUNCATE\s+TABLE\b/i.test(text)) {
    return "Blocked destructive SQL command (DROP TABLE/DATABASE/SCHEMA or TRUNCATE TABLE).";
  }

  if (process.env.KAIRO_ALLOW_FORCE_PUSH !== "1") {
    if (/\bgit\s+push\b/i.test(text) && /(?:^|\s)(--force|-f|--force-with-lease)(?:\s|$)/i.test(text)) {
      return "Blocked git push --force. Set KAIRO_ALLOW_FORCE_PUSH=1 only if explicitly approved.";
    }
  }

  if (/\bgit\s+reset\s+--hard\b/i.test(text)) {
    return "Blocked destructive command: git reset --hard is denied by Kairo safety guard.";
  }

  if (/\bSet-Content\b/i.test(text) && /-Encoding\s+UTF8\b/i.test(text)) {
    return "Blocked PowerShell 5.1 BOM footgun: Set-Content -Encoding UTF8 writes a UTF-8 BOM. Use UTF8Encoding($false), Node, or Python.";
  }

  if (process.env.KAIRO_ALLOW_ENGINE_EDIT !== "1") {
    const mentionsEngine = /backend[\\/]+app[\\/]+engine(?:[\\/]|$|\s|["'])/i.test(text);
    const hasWriteOrDelete = /\b(Set-Content|Add-Content|Out-File|Remove-Item|Move-Item|Copy-Item|Rename-Item|Clear-Content|del|erase|rm|mv|cp|sed\s+-i|WriteAllText)\b|>/i.test(text);
    if (mentionsEngine && hasWriteOrDelete) {
      return "Blocked shell write/delete targeting locked backend/app/engine/. Set KAIRO_ALLOW_ENGINE_EDIT=1 only for authorized promotions.";
    }
  }

  return null;
}

function collectCommands(toolName, args) {
  const cmds = [];
  if (!args || typeof args !== "object") return cmds;

  if (toolName === "run_command" && typeof args.CommandLine === "string") {
    cmds.push(args.CommandLine);
  }
  if (/run_checks$/i.test(toolName) && Array.isArray(args.commands)) {
    for (const entry of args.commands) {
      if (entry && typeof entry.command === "string") {
        cmds.push(entry.command);
      }
    }
  }
  if (/apply_edits$/i.test(toolName) && typeof args.verify === "string") {
    cmds.push(args.verify);
  }
  return cmds;
}

function collectPaths(toolName, args) {
  const paths = [];
  if (!args || typeof args !== "object") return paths;

  if ((toolName === "edit_file" || toolName === "write_file") && typeof args.Path === "string") {
    paths.push(args.Path);
  }
  if (/apply_edits$/i.test(toolName) && Array.isArray(args.edits)) {
    for (const entry of args.edits) {
      if (entry && typeof entry.path === "string") {
        paths.push(entry.path);
      }
    }
  }
  return paths;
}

let raw = "";
try {
  raw = fs.readFileSync(0, "utf8");
} catch {
  allow();
}

let payload;
try {
  payload = JSON.parse(raw || "{}");
} catch {
  allow();
}

const toolCall = payload && payload.toolCall ? payload.toolCall : {};
const toolName = String(toolCall.name || "");
const args = toolCall.args || {};

for (const cmd of collectCommands(toolName, args)) {
  const reason = checkCommand(cmd);
  if (reason) deny(reason);
}

if (process.env.KAIRO_ALLOW_ENGINE_EDIT !== "1") {
  for (const targetPath of collectPaths(toolName, args)) {
    if (isEnginePath(targetPath)) {
      deny(`Blocked unauthorized edit to locked production engine: ${normalizePath(targetPath)}. Set KAIRO_ALLOW_ENGINE_EDIT=1 only for authorized promotions.`);
    }
  }
}

allow();
