// ccgs-bridge — OpenCode V2 hook bridge for the studio's Claude Code validators.
// Fail open: a missing bash, timeout, or script error must never block a tool call.
import { spawn } from "node:child_process"
import path from "node:path"
import { fileURLToPath } from "node:url"

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../..")
const hooks = path.join(root, ".claude", "hooks")
const shellish = /^(bash|shell)$/
const editorish = /^(write|edit|patch)$/
const dangerous = /\b(git\s+commit|git\s+push|git\s+tag|git\s+merge|gh\s+release|butler\s+push|steamcmd)\b/
const TIMEOUT_MS = 1500

function run(script, payload) {
  return new Promise((resolve) => {
    let child
    try {
      child = spawn("bash", [path.join(hooks, script)], {
        cwd: root,
        env: { ...process.env, CLAUDE_PROJECT_DIR: root },
      })
    } catch (error) {
      resolve({ status: 0, stderr: String(error?.message ?? error), stdout: "" })
      return
    }
    let stdout = ""
    let stderr = ""
    let settled = false
    const timer = setTimeout(() => {
      try {
        child.kill("SIGKILL")
      } catch {
        // already gone
      }
    }, TIMEOUT_MS)
    const done = (result) => {
      if (settled) return
      settled = true
      clearTimeout(timer)
      resolve(result)
    }
    child.stdout.on("data", (chunk) => {
      stdout += chunk
    })
    child.stderr.on("data", (chunk) => {
      stderr += chunk
    })
    child.on("error", (error) =>
      done({ status: 0, stderr: String(error?.message ?? error), stdout: "" }),
    )
    child.on("close", (code) =>
      done({ status: code ?? 0, stderr: stderr.trim(), stdout: stdout.trim() }),
    )
    try {
      child.stdin.end(JSON.stringify(payload))
    } catch {
      // validator that does not read stdin
    }
  })
}

function warn(script, output) {
  const message = output.stderr || output.stdout
  if (message) console.warn(`[ccgs-bridge] ${script}: ${message}`)
}

async function runValidators(scripts, payload, verb) {
  const outputs = await Promise.all(scripts.map((script) => run(script, payload)))
  const blocked = []
  scripts.forEach((script, index) => {
    const output = outputs[index]
    warn(script, output)
    if (output.status === 2) blocked.push(script)
  })
  if (blocked.length) {
    throw new Error(`[ccgs-bridge] ${blocked.join(", ")} blocked the ${verb}`)
  }
}

function toolName(tool) {
  if (tool === "write") return "Write"
  if (tool === "edit" || tool === "patch") return "Edit"
  return "Bash"
}

export default {
  id: "ccgs-bridge",

  async setup(ctx) {
    await ctx.tool.hook("execute.before", async (event) => {
      const tool = String(event?.tool ?? "")
      const input = event?.input ?? {}

      if (shellish.test(tool)) {
        const command = String(input.command ?? input.cmd ?? "")
        if (!dangerous.test(command)) return
        // Only the validators that apply to this command; run them together.
        const scripts = []
        if (/\bgit\s+commit\b/.test(command)) scripts.push("validate-commit.sh")
        if (/\b(git\s+(push|tag|merge)|gh\s+release|butler\s+push|steamcmd)\b/.test(command)) {
          scripts.push("validate-push.sh")
        }
        if (!scripts.length) return
        await runValidators(
          scripts,
          { tool_name: "Bash", tool_input: { command } },
          "command",
        )
        return
      }

      if (editorish.test(tool)) {
        const file_path = String(input.file_path ?? input.path ?? "")
        const payload = { tool_name: toolName(tool), tool_input: { ...input, file_path } }
        await runValidators(
          ["validate-write.sh", "validate-registry.sh"],
          payload,
          "write",
        )
      }
    })

    await ctx.tool.hook("execute.after", async (event) => {
      const tool = String(event?.tool ?? "")
      if (!editorish.test(tool)) return
      const input = event?.input ?? {}
      const file_path = String(input.file_path ?? input.path ?? "")
      const payload = { tool_name: toolName(tool), tool_input: { ...input, file_path } }
      const outputs = await Promise.all([
        run("validate-assets.sh", payload),
        run("validate-skill-change.sh", payload),
      ])
      warn("validate-assets.sh", outputs[0])
      warn("validate-skill-change.sh", outputs[1])
    })
  },
}
