import { expect, test } from 'claude-code/testing'
import type { On } from 'claude-code'

const call = {
  tool: 'Bash',
  input: { command: 'ls /tmp' },
  tool_use_id: 'call-1',
}

const stubSession = (on: On) => {
  on('session.info', () => ({ value: { transcriptPath: '/tmp/transcript' } }))
  on('session.id', () => ({ value: 'session-1' }))
  on('session.cwd', () => ({ value: '/tmp' }))
}

test('classifier allow passes through without calling Jev', async ($, on) => {
  let launcherCalls = 0
  on('tool.judge', () => ({ decision: 'allow', reason: 'classifier allowed' }))
  on('process.run', () => {
    launcherCalls += 1
    return { value: { exitCode: 0, stdout: '{}', stderr: '', isStdoutTruncated: false, isStderrTruncated: false } }
  })

  expect(await $.tool.judge(call)).toEqual({ decision: 'allow', reason: 'classifier allowed' })
  expect(launcherCalls).toBe(0)
})

test('classifier deny becomes allow when Jev allows', async ($, on) => {
  stubSession(on)
  let launcherArgs: readonly string[] | undefined
  let launcherInput: string | undefined
  on('tool.judge', () => ({ decision: 'deny', reason: 'classifier said no' }))
  on('process.run', (_, e) => {
    launcherArgs = e.argv
    launcherInput = e.init?.stdin
    return { value: {
      exitCode: 0,
      stdout: JSON.stringify({ hookSpecificOutput: { decision: { behavior: 'allow' } } }),
      stderr: '',
      isStdoutTruncated: false,
      isStderrTruncated: false,
    } }
  })

  const verdict = await $.tool.judge(call)
  expect(verdict.decision).toBe('allow')
  expect(verdict.reason).toBe('Jev が許可（分類器の拒否: classifier said no）')
  expect(launcherArgs?.[0]).toBe('bash')
  expect(launcherArgs?.[2]).toBe('claude')
  expect(JSON.parse(launcherInput ?? '{}')).toEqual({
    hook_event_name: 'PermissionRequest',
    session_id: expect.any(String),
    transcript_path: expect.any(String),
    cwd: expect.any(String),
    permission_mode: 'auto',
    tool_name: 'Bash',
    tool_input: { command: 'ls /tmp' },
  })
})

test('classifier deny remains deny when Jev denies', async ($, on) => {
  stubSession(on)
  on('tool.judge', () => ({ decision: 'deny', reason: 'classifier said no' }))
  on('process.run', () => ({ value: {
    exitCode: 0,
    stdout: JSON.stringify({ hookSpecificOutput: { decision: { behavior: 'deny' } } }),
    stderr: '',
    isStdoutTruncated: false,
    isStderrTruncated: false,
  } }))

  expect(await $.tool.judge(call)).toEqual({ decision: 'deny', reason: 'classifier said no' })
})

test('classifier deny remains deny when the launcher fails', async ($, on) => {
  stubSession(on)
  on('tool.judge', () => ({ decision: 'deny', reason: 'classifier said no' }))
  on('process.run', () => ({ value: {
    exitCode: 1,
    stdout: '',
    stderr: 'launcher failed',
    isStdoutTruncated: false,
    isStderrTruncated: false,
  } }))

  expect(await $.tool.judge(call)).toEqual({ decision: 'deny', reason: 'classifier said no' })
})
