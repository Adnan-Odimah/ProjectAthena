# Safety basics

## Kill switch

| Telegram | Effect |
| --- | --- |
| `/stop` | Nothing new starts, and replies still being written are discarded |
| `/status` | Running or stopped, and the last action |
| `/resume` | Allow work again |

These are answered without the model. The stop survives restarts.
Any new feature that acts must check `killswitch.stopped()` and call
`actionlog.log()`.

Limits:

- It does not undo finished actions, or cancel a model request already running.
- It covers the Telegram channel. OpenJarvis's own scheduler and local HTTP API
  are not covered.
- A `/stop` sent while the service is down is dropped. Send it again.
- Backup: `qm stop 300` on the Proxmox host.

## Action log

`~/.openjarvis/athena/actions.jsonl`: time, action, reason and result.
No message text or secrets.

## Spending caps

The model is local and no paid keys are configured, so nothing can spend money.
Before adding any paid key, set a spending limit on it with its provider.
