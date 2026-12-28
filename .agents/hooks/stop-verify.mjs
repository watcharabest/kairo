import { spawnSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";

function emit(obj) {
  process.stdout.write(JSON.stringify(obj));
  process.exit(0);
}

function parseCliArgs(argv) {
  const opts = { forceCheck: false, skipSlow: false, cwd: "" };
  for (let i = 0; i < argv.length; i += 1) {
    const token = argv[i];
    if (token === "--force-check") opts.forceCheck = true;
    else if (token === "--skip-slow") opts.skipSlow = true;
    else if (token === "--cwd" && i + 1 < argv.length) {
      opts.cwd = argv[i + 1];
      i += 1;
    }
  }
  return opts;
}

function summarize(text) {
  const clean = String(text || "").trim().replace(/\s+/g, " ");
  return clean.length > 260 ? `${clean.slice(0, 260)}...` : clean;
}

function runStep(cmd, args, cwd, timeoutMs = 150000) {
  const res = spawnSync(cmd, args, {
    cwd,
    encoding: "utf8",
    timeout: timeoutMs,
    windowsHide: true,
    shell: process.platform === "win32" && /\.cmd$/i.test(cmd),
  });
  return {
    ok: res.status === 0 && !res.error,
    output: res.error ? String(res.error.message) : `${res.stdout || ""}\n${res.stderr || ""}`.trim(),
  };
}

const cli = parseCliArgs(process.argv.slice(2));
let payload = {};
if (!cli.forceCheck) {
  try {
    const raw = fs.readFileSync(0, "utf8");
    payload = JSON.parse(raw || "{}");
  } catch {
    emit({ decision: "allow" });
  }

  const terminationReason = String(payload.terminationReason || "");
  if (terminationReason && terminationReason !== "NO_TOOL_CALL") {
    emit({ decision: "allow" });
  }
  if (payload.continuationActive === true || (Number(payload.executionNum) || 0) >= 2) {
    emit({ decision: "allow" });
  }
}

const repoRoot = path.resolve(cli.cwd || payload.cwd || process.cwd());
const statusRes = spawnSync("git", ["status", "--porcelain"], {
  cwd: repoRoot,
  encoding: "utf8",
  timeout: 10000,
  windowsHide: true,
});

const changedFiles = (statusRes.stdout || "")
  .split(/\r?\n/)
  .filter((line) => line.length >= 4)
  .map((line) => line.slice(3).trim().replace(/\\/g, "/"));

const relevantPrefixes = ["backend/", "frontend/", ".agents/", ".github/", "supabase/"];
const hasRelevantChanges = changedFiles.some((f) =>
  relevantPrefixes.some((prefix) => f.startsWith(prefix)) && !f.startsWith("backend/skills_rd/")
);

if (!cli.forceCheck && !hasRelevantChanges) {
  emit({ decision: "allow" });
}

const backendChanged = changedFiles.some((f) => f.startsWith("backend/") && !f.startsWith("backend/skills_rd/"));
const frontendChanged = changedFiles.some((f) => f.startsWith("frontend/"));

const failures = [];

const astRes = runStep(
  "uv",
  [
    "run",
    "--directory",
    "backend",
    "--python-preference",
    "only-system",
    "python",
    "../.agents/hooks/ast_guard.py",
    "--repo-root",
    repoRoot,
    "--check-diff",
  ],
  repoRoot,
  30000
);
if (!astRes.ok) {
  failures.push(`ast_guard failed: ${summarize(astRes.output)}`);
}

if (!cli.skipSlow && (backendChanged || cli.forceCheck)) {
  const pytestRes = runStep(
    "uv",
    ["run", "--directory", "backend", "--python-preference", "only-system", "python", "-m", "pytest", "-q"],
    repoRoot,
    150000
  );
  if (!pytestRes.ok) {
    failures.push(`pytest failed: ${summarize(pytestRes.output)}`);
  }
}

if (!cli.skipSlow && (frontendChanged || cli.forceCheck)) {
  const npmBin = process.platform === "win32" ? "npm.cmd" : "npm";
  const tscRes = runStep(npmBin, ["--prefix", "frontend", "run", "typecheck"], repoRoot, 60000);
  if (!tscRes.ok) {
    failures.push(`frontend typecheck failed: ${summarize(tscRes.output)}`);
  }
}

if (failures.length > 0) {
  emit({
    decision: "continue",
    reason: `Stop hook verification failed: ${failures.join(" | ")}`,
  });
}

emit({ decision: "allow" });
