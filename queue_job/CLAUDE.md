# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What This Is

`queue_job` is an OCA (Odoo Community Association) addon for Odoo 18.0 that provides an asynchronous job queue backed by PostgreSQL. Jobs are Python method calls serialized into the `queue.job` model and executed by the Jobrunner process via HTTP requests to Odoo workers.

## Running Tests

This is an Odoo addon — tests run via Odoo's test runner, not pytest directly:

```bash
# Run all tests for this module
odoo-bin -d <dbname> --test-enable --stop-after-init -i queue_job

# Run a single test file (use --test-tags)
odoo-bin -d <dbname> --test-enable --stop-after-init --test-tags queue_job.TestClassName

# Enable debug logging for the job runner
odoo-bin --log-handler=odoo.addons.queue_job:DEBUG
```

To skip job enqueueing in tests and run methods synchronously:
```python
cls.env = cls.env(context=dict(cls.env.context, queue_job__no_delay=True))
```

To skip job enqueueing during development:
```bash
QUEUE_JOB__NO_DELAY=1 odoo-bin ...
```

## Architecture

### Core Flow
1. **Enqueuing**: `model.with_delay().method(args)` → `models/base.py` injects `with_delay()` and `delayable()` on all Odoo models → creates a `Job` object (`job.py`) → stored in `queue.job` table → PostgreSQL NOTIFY sent
2. **Dispatching**: `jobrunner/runner.py` listens for NOTIFY, maintains an in-memory priority queue, sends HTTP `GET /queue_job/runjob?db=...&job_uuid=...` to Odoo
3. **Execution**: `controllers/main.py` handles the HTTP request, loads the job, executes the method in its own transaction

### Key Files
- [job.py](job.py) — `Job` class: serialization/deserialization of method calls, state machine (`pending → enqueued → started → done/failed`)
- [delay.py](delay.py) — `Delayable`, `DelayableRecordset`, `group()`, `chain()`: the builder API for constructing job graphs
- [models/base.py](models/base.py) — injects `with_delay()` and `delayable()` onto all Odoo models
- [models/queue_job.py](models/queue_job.py) — `queue.job` ORM model (the database table)
- [models/queue_job_function.py](models/queue_job_function.py) — `queue.job.function`: per-method configuration (channel, retry pattern, related action)
- [jobrunner/runner.py](jobrunner/runner.py) — the Jobrunner process/thread that dispatches jobs
- [jobrunner/channels.py](jobrunner/channels.py) — channel capacity management and priority queue logic
- [exception.py](exception.py) — `RetryableJobError` (triggers retry), `FailedJobError` (marks failed), `NoSuchJobError`
- [tests/common.py](tests/common.py) — `trap_jobs()` context manager for testing job enqueueing

### Job Graphs
Jobs can form dependency graphs using `chain()` and `group()` from `delay.py`. A failed job blocks dependent jobs (they stay in `wait_dependencies` state). Jobs not in the dependency path continue executing.

### Channels
Channels limit concurrency. Configured via `ODOO_QUEUE_JOB_CHANNELS` env var or `queue.job.channel` records. Default: `root:1`. Sub-channels inherit from parent.

### Configuration (Odoo config file)
```ini
[queue_job]
channels = root:2
scheme = https
host = load-balancer
port = 443
```

## Testing Patterns

Preferred approach — split into two tests:
```python
from odoo.addons.queue_job.tests.common import trap_jobs

def test_enqueuing(self):
    with trap_jobs() as trap:
        self.env["my.model"].method_that_enqueues()
        trap.assert_jobs_count(1, only=self.env["my.model"].my_job_method)
        trap.assert_enqueued_job(
            self.env["my.model"].my_job_method,
            args=("arg",),
            kwargs=dict(k=1),
            properties=dict(priority=15),
        )

def test_job_method(self):
    # test the method directly, synchronously
    self.env["my.model"].browse(1).my_job_method("arg", k=1)
```
