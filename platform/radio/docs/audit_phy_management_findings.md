# UE management-channel timeout investigation

Scope: read-only investigation; no service restart, PAM/SSH configuration change, CPU-affinity change, routing change, or RF launch by this audit.

## Observed failure and exclusions

The UE journal contains successful SSH password authentication followed by `pam_systemd` session-creation timeout, and an earlier logind scope-abandon timeout. At recovery, several queued sessions are created and removed within milliseconds. This places the observed delay in session management after network connection/authentication, rather than proving a bad password or management-network throughput failure.

The no-RF baseline shows PID 1, systemd-logind (PID 1321), system D-Bus (PID 1285), and sshd (PID 1711) as SCHED_OTHER with CPUs 0–15 allowed. No configured CPU quota or persistent service affinity restriction was found. TasksMax is 37987, pids.events.max is zero, memory OOM counters are zero, and systemctl reports no pending jobs. Only the desktop and observation sessions remain. These observations do not prove that no transient blocking happens during RF.

## Persistent-session observation

`audit_phy_management_watch.py` establishes exactly one SSH transport and one persistent remote Python exec channel, with keepalive. Its read-only observer runs on UE CPU 1 at nice 10 for a bounded 600 seconds, recording every two seconds:

- PID 1, systemd-logind, D-Bus, sshd and all UE threads: policy, priority, allowed CPUs, current CPU/state/wchan, cumulative runtime and runnable waiting time.
- Management-service kernel stacks and cgroup CPU/pids/memory counters.
- System CPU/memory/I/O pressure and session scope states.
- UE monotonic/wall time and local receive wall time. UE's approximately +151.8-second wall-clock offset must be accounted for when comparing hosts; this observer does not adjust time.

Evidence streams to `evidence/management-watch-20261114.jsonl`; `audit_phy_management_summary.py` produces the compact `evidence/management-watch-summary-20261114.json`.

The first observer completed normally after 600 seconds (exit 0), yielding 300 snapshots. Its maximum sampling gap was 2.01342 seconds. Across the full run, the largest per-interval runnable-wait increments were 0.254 ms for PID 1, 0.245 ms for logind, and 2.107 ms for system D-Bus. The sole observed PID-1 blocking episode is the short RCU wait described below; no two-minute stall was reproduced while the main agent retained its command bridge through each RF run.

During mac95, the main agent kept its command bridge session open through RF startup, measurement, and stop. The RF process was inside the still-active `session-3473.scope`. The observer continued at approximately 2.01-second intervals. PID 1/logind runnable-wait increments remained below 0.02 ms per interval, and system D-Bus below 0.5 ms; all were sampled sleeping in epoll. No management-service CPU starvation was observed in that interval. The scope was removed after the RF process exited. This supports retaining the bridge as an operational workaround; it does not identify the earlier timeout's ultimate cause.

At local Unix time 1794586881.634, while a later `session-3474.scope` was being created and before that run's RF process appeared, PID 1 was sampled in uninterruptible D state with zero runnable-wait increment. Its kernel stack was:

```text
__wait_rcu_gp
synchronize_rcu
rcu_sync_enter
cgroup_procs_write_start
__cgroup_procs_write
cgroup_procs_write
cgroup_file_write
kernfs_fop_write_iter
vfs_write
```

It had returned to epoll by the next two-second sample. This is direct evidence that this host's session/cgroup path can wait for an RCU grace period, but it is **not** a capture of the earlier two-minute stall. Linux documentation describes how a CPU-bound real-time task can prevent an RCU reader or RCU thread from progressing. The observed RR97 UE RX thread on CPU 3 is therefore a more precise diagnostic target than assuming CPU 0 or logind itself was starved. See [Linux RCU stall mechanisms](https://www.kernel.org/doc/html/latest/RCU/stallwarn.html).

A narrowly scoped future comparison could temporarily change only the owned `UEthread_0` from RR97 to SCHED_OTHER while retaining its CPU-3 affinity, then compare management responsiveness and RF performance. This was proposed to the main agent and has not been performed by this audit. Raising system-service priorities or changing global RT budgets is not established as necessary. The observer source has also been extended for future runs to include RCU kernel threads, softirq counters, and selected kernel RCU/preemption configuration; the first already-running observer uses its original source snapshot.

## Mechanism to distinguish

The upstream systemd v255 implementation synchronously asks PID 1 to abandon a session scope as part of logind's session-stop path. Thus closing an SSH launch session while a background RF process remains in its scope can exercise a different path from keeping the bridge open until RF stops. This is a source-supported hypothesis, not a proven diagnosis of this host. See [logind session-stop implementation](https://github.com/systemd/systemd/blob/v255/src/login/logind-session.c#L765) and [scope-abandon D-Bus call](https://github.com/systemd/systemd/blob/v255/src/login/logind-dbus.c#L3961).

Future diagnosis should retain one established observer/control session before RF starts. If the failure recurs, inspect the saved management-service `state/wchan/stack` and `schedstat` deltas: a runnable thread accumulating wait indicates scheduling starvation; a sleeping thread with negligible queue wait and an outstanding bus/session operation indicates a different blocking path. The read-only `systemctl list-jobs` and D-Bus query latency can then be sampled through an already-established bridge with short command timeouts. Repeated new SSH authentication attempts add queued session work and obscure this distinction.

No recommendation to modify SSH/PAM, restart logind, pin system services, or alter Clash routing is justified by the present evidence. The repeated tunnel table-9999 rules are a separate cleanup concern; table 2022 was not touched.
