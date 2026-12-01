"""Launch Taskiq with Windows selector loop in the parent and spawned children."""

import asyncio
import sys

# On Windows multiprocessing spawn imports this module before worker setup.
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

if __name__ == "__main__":
    from taskiq.__main__ import main

    sys.argv[1:] = [
        "worker",
        "radar.queue.broker:broker",
        "radar.worker.tasks",
        "--workers",
        "1",
        "--max-async-tasks",
        "2",
        "--max-prefetch",
        "0",
        "--ack-type",
        "manual",
        "--wait-tasks-timeout",
        "30",
        *sys.argv[1:],
    ]
    main()
