import { spawn } from 'node:child_process'
import { existsSync } from 'node:fs'
import { join } from 'node:path'
import { setTimeout as delay } from 'node:timers/promises'
import { fileURLToPath } from 'node:url'

const root = fileURLToPath(new URL('../', import.meta.url))
const windows = process.platform === 'win32'
const venv = join(root, '.venv', windows ? 'Scripts' : 'bin', windows ? 'python.exe' : 'python')
const python = existsSync(venv) ? venv : 'python'
const children = []

let stopping = false
function stop(code) {
  if (stopping) return
  stopping = true
  process.exitCode = code
  for (const child of children) {
    if (child.exitCode !== null || child.signalCode !== null || child.pid === undefined) continue
    if (windows) {
      // The Windows virtual environment launcher can have its own Python child.
      const terminate = spawn('taskkill', ['/pid', String(child.pid), '/t', '/f'], { stdio: 'ignore', windowsHide: true })
      terminate.on('error', () => child.kill())
    } else {
      child.kill()
    }
  }
}

function start(name, executable, args) {
  const child = spawn(executable, args, { cwd: root, stdio: 'inherit' })
  children.push(child)
  child.on('error', error => {
    console.error(`Could not start ${name}. ${error.message}`)
    stop(1)
  })
  child.on('exit', code => stop(code ?? 1))
}
process.on('SIGINT', () => stop(130))
process.on('SIGTERM', () => stop(143))

start('Python API', python, ['-m', 'uvicorn', 'services.orchestrator.server:app', '--host', '127.0.0.1', '--port', '8000'])

// Vite can open the demo page as soon as it starts, so wait for the API first.
const deadline = Date.now() + 30_000
while (!stopping) {
  try {
    const response = await fetch('http://127.0.0.1:8000/api/health', { signal: AbortSignal.timeout(1000) })
    await response.body?.cancel()
    if (response.ok) break
  } catch {
    // The listener may not be ready yet.
  }
  if (Date.now() >= deadline) {
    console.error('The Python API did not become ready on port 8000.')
    stop(1)
    break
  }
  await delay(250)
}

if (!stopping) {
  start('Vite', process.execPath, [join(root, 'node_modules', 'vite', 'bin', 'vite.js'),
    '--host', '127.0.0.1', ...process.argv.slice(2)])
}
