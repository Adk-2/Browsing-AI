import { spawnSync } from 'node:child_process';
import { existsSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

const root = fileURLToPath(new URL('../../', import.meta.url));
const python = fileURLToPath(new URL(process.platform === 'win32'
  ? '../../.venv/Scripts/python.exe' : '../../.venv/bin/python', import.meta.url));
if (!existsSync(new URL('../dist/index.html', import.meta.url))) {
  throw new Error('Run npm run build before integration tests.');
}
const result = spawnSync(python, ['-m', 'unittest', 'tests.test_web_api', 'tests.test_web_integration', '-v'], {
  cwd: root, stdio: 'inherit'
});
if (result.error) throw result.error;
process.exit(result.status ?? 1);
