"""Minimal Agent Framework workflow runner: a linear graph of executors passing one state object.

A Workflow instance cannot run concurrently, so a new graph is built per execution (cheap).
"""

import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from agent_framework import Executor, WorkflowBuilder, WorkflowContext, handler
from opentelemetry import trace

log = logging.getLogger("afn.agents.workflow")
tracer = trace.get_tracer("afn.agents")


@dataclass
class FlowState:
    """Base class for workflow states; steps mutate it and the last step yields it."""

    error: BaseException | None = field(default=None, repr=False)
    trail: list[str] = field(default_factory=list)

    def __deepcopy__(self, memo: dict) -> "FlowState":
        # Agent Framework deep-copies messages between executors. The state is one shared, mutable object (it holds
        # clients and the Decision being built), so it is passed by reference.
        return self


StepFn = Callable[[Any], Awaitable[None]]


class Step(Executor):
    def __init__(self, step_id: str, fn: StepFn, last: bool):
        super().__init__(id=step_id)
        self._fn = fn
        self._last = last

    @handler
    async def run(self, state: FlowState, ctx: WorkflowContext[FlowState, FlowState]) -> None:
        if state.error is None:
            try:
                await self._fn(state)
                state.trail.append(self.id)
            except Exception as exc:  # carried to the caller; the workflow itself completes
                state.error = exc
        if self._last:
            await ctx.yield_output(state)
        else:
            await ctx.send_message(state)


async def run_flow(name: str, steps: Sequence[tuple[str, StepFn]], state: FlowState) -> FlowState:
    executors = [Step(f"{name}.{sid}", fn, i == len(steps) - 1) for i, (sid, fn) in enumerate(steps)]
    builder = WorkflowBuilder(start_executor=executors[0], name=name)
    for a, b in zip(executors, executors[1:], strict=False):
        builder.add_edge(a, b)
    workflow = builder.build()
    with tracer.start_as_current_span(f"workflow.{name}"):
        result = await workflow.run(state)
    outputs = result.get_outputs()
    final = outputs[-1] if outputs else state
    if final.error is not None:
        raise final.error
    return final
