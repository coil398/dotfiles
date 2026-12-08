import type { Register } from 'claude-code'

export const register: Register = on => {
  on('tool.judge', async ($, e, next) => {
    const verdict = await next(e)
    if (verdict.decision !== 'deny' || next.origin.plugin !== 'engine') {
      return verdict
    }

    const { transcriptPath } = await $.session.info()
    const payload = {
      hook_event_name: 'PermissionRequest',
      session_id: await $.session.id(),
      transcript_path: transcriptPath ?? '',
      cwd: await $.session.cwd(),
      permission_mode: 'auto',
      tool_name: e.tool,
      tool_input: e.input,
    }
    const result = await $.process.run(
      ['bash', `${$.plugin.root}/../permission-launcher.sh`, 'claude'],
      { stdin: JSON.stringify(payload), timeoutMs: 20000 },
    )

    if (result.exitCode === 0) {
      try {
        const response = JSON.parse(result.stdout)
        if (response?.hookSpecificOutput?.decision?.behavior === 'allow') {
          return {
            decision: 'allow',
            reason: `Jev が許可（分類器の拒否: ${verdict.reason ?? ''}）`,
          }
        }
      } catch {
        // Invalid launcher output keeps the classifier's denial.
      }
    }
    return verdict
  }).catch(($, e, next) => next.called ? next(e) : { decision: 'deny' })
}
