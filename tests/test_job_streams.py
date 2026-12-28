"""SSE wakeups, expiry, heartbeat and disconnect cleanup without polling sleeps."""

import asyncio
import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from starlette.requests import ClientDisconnect

from agent.progress import ProgressNotice
from api.job_routes import JobEventResponse, event_frames
from api.jobs import JobConfig, JobError, JobManager
from tests.test_jobs import ControlledService


class JobStreamTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.service = ControlledService()
        self.manager = JobManager(self.service, JobConfig(
            max_queue_size=1, max_retained_jobs=2, max_streams=1, heartbeat_seconds=0.02,
        ))
        self.manager.start()
        self.job = self.manager.submit("hold")
        await asyncio.to_thread(self.service.started.get, True, 3)
        self.request = SimpleNamespace(is_disconnected=AsyncMock(return_value=False))

    async def asyncTearDown(self):
        self.service.release.set()
        await asyncio.to_thread(self.manager.stop)

    def stream(self):
        subscription = self.manager.subscribe(self.job.job_id)
        generator = event_frames(self.manager, subscription, self.request)
        self.addAsyncCleanup(generator.aclose)
        return subscription, generator

    async def initial_events(self, generator):
        for _ in range(3):  # queued, running, actual task_created from the fake executor.
            await anext(generator)

    async def test_idle_heartbeat_is_unsequenced_and_unretained(self):
        subscription, generator = self.stream()
        await self.initial_events(generator)
        last_id = self.manager.get(self.job.job_id).last_event_id
        frame = await asyncio.wait_for(anext(generator), 2)
        self.assertTrue(frame.startswith("event: heartbeat\n"))
        self.assertNotIn("id: ", frame)
        self.assertIn("timestamp", frame)
        self.assertEqual(self.manager.get(self.job.job_id).last_event_id, last_id)
        await generator.aclose()
        self.assertEqual(self.manager.stream_count, 0)

    async def test_notifications_deliver_ordered_events_and_terminal_closes(self):
        subscription, generator = self.stream()
        frames = [await anext(generator) for _ in range(3)]
        self.service.release.set()
        async with asyncio.timeout(3):
            frames.extend([frame async for frame in generator])
        ids = [int(frame.splitlines()[0][4:]) for frame in frames if frame.startswith("id: ")]
        self.assertEqual(ids, list(range(1, len(ids) + 1)))
        self.assertIn("event: completed", frames[-1])
        self.assertEqual(self.manager.stream_count, 0)

    async def test_disconnect_releases_subscription_and_leaves_job_running(self):
        subscription, generator = self.stream()
        await self.initial_events(generator)
        self.request.is_disconnected.return_value = True
        subscription.wakeup.set()
        with self.assertRaises(StopAsyncIteration):
            await anext(generator)
        self.assertEqual(self.manager.stream_count, 0)
        self.assertEqual(self.manager.get(self.job.job_id).state, "running")

    async def test_cancelled_stream_wait_cleans_up_without_cancelling_job(self):
        subscription, generator = self.stream()
        waiting = asyncio.Event()

        class ObservedEvent(asyncio.Event):
            async def wait(self):
                waiting.set()
                return await super().wait()

        subscription.wakeup = ObservedEvent()
        await self.initial_events(generator)
        pending = asyncio.create_task(anext(generator))
        await asyncio.wait_for(waiting.wait(), 2)
        pending.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await pending
        self.assertEqual(self.manager.stream_count, 0)
        self.assertEqual(self.manager.get(self.job.job_id).state, "running")

    async def test_socket_failure_closes_generator_suspended_at_yield(self):
        subscription = self.manager.subscribe(self.job.job_id)
        response = JobEventResponse(self.manager, subscription, self.request)

        async def send(message):
            if message["type"] == "http.response.body":
                raise OSError("Disconnected socket")

        scope = {"type": "http", "asgi": {"spec_version": "2.4"}}
        with self.assertRaises(ClientDisconnect):
            await response(scope, AsyncMock(), send)
        self.assertEqual(self.manager.stream_count, 0)
        self.assertEqual(self.manager.get(self.job.job_id).state, "running")

    async def test_stream_limit_and_pinned_metadata_are_bounded(self):
        cancelled = self.manager.submit("private")
        self.manager.cancel(cancelled.job_id)
        subscription = self.manager.subscribe(cancelled.job_id)
        try:
            with self.assertRaises(JobError) as caught:
                self.manager.subscribe(self.job.job_id)
            self.assertEqual(caught.exception.code, "stream_limit")
            with self.assertRaises(JobError) as caught:
                self.manager.submit("capacity")
            self.assertEqual(caught.exception.code, "job_retention_full")
            self.assertEqual(len(self.manager._jobs), 2)
        finally:
            self.manager.unsubscribe(subscription)
        accepted = self.manager.submit("capacity")
        self.manager.cancel(accepted.job_id)
        with self.assertRaises(JobError):
            self.manager.get(cancelled.job_id)

    async def test_expiry_before_and_during_stream_is_explicit(self):
        # Keep the same live job but reduce its retained tail for this expiry test.
        from collections import deque

        with self.manager.changed:
            record = self.manager._jobs[str(self.job.job_id)]
            record.events = deque(record.events, maxlen=2)
        with self.assertRaises(JobError) as caught:
            self.manager.subscribe(self.job.job_id, 0)
        self.assertEqual(caught.exception.code, "events_expired")
        subscription, generator = self.stream()
        first = await anext(generator)
        self.assertTrue(first.startswith("id: 2\n"))
        for iteration in range(4):
            self.manager._observe(self.job.job_id, ProgressNotice(kind="model_request", iteration=iteration))
        await anext(generator)  # Already copied event 3 may finish before detecting the gap.
        async with asyncio.timeout(2):
            frame = await anext(generator)
            while frame.startswith("event: heartbeat\n"):
                frame = await anext(generator)
        self.assertTrue(frame.startswith("event: history_expired\n"))
        self.assertNotIn("id: ", frame)
        with self.assertRaises(StopAsyncIteration):
            await anext(generator)
        self.assertEqual(self.manager.stream_count, 0)

    async def test_subscribers_receive_same_shared_history(self):
        # Raising the configured stream count for a second client keeps independent cursors.
        self.manager.config = JobConfig(max_queue_size=1, max_retained_jobs=2, max_streams=2)
        left = self.manager.subscribe(self.job.job_id, 1)
        right = self.manager.subscribe(self.job.job_id, 2)
        try:
            first, _ = self.manager.read_events(left)
            second, _ = self.manager.read_events(right)
            self.assertEqual([event.event_id for event in first], [2, 3])
            self.assertEqual([event.event_id for event in second], [3])
            self.assertIs(first[-1], second[-1])
            self.assertEqual(self.manager.stream_count, 2)
        finally:
            self.manager.unsubscribe(left)
            self.manager.unsubscribe(right)


if __name__ == "__main__":
    unittest.main()
