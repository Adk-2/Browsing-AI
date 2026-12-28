"""Optional LangGraph wrapper with no checkpointer, store, callbacks or telemetry."""

from .operations import ResearchOperations


class ResearchWorkflow:
    def __init__(self, retriever, **options):
        try:
            from langgraph.graph import END, START, StateGraph
            from langsmith import tracing_context
        except ImportError:
            raise RuntimeError("Install the optional requirements-research.txt to use the research graph") from None
        from .state import ResearchState
        self.operations = ResearchOperations(retriever, **options)
        self._tracing_context = tracing_context
        ops = self.operations
        with tracing_context(enabled=False):
            graph = StateGraph(ResearchState)
            graph.add_node("retrieve", ops.retrieve)
            graph.add_node("prepare_context", ops.prepare)
            graph.add_node("construct_answer", ops.construct)
            graph.add_node("validate_output", ops.validate)
            graph.add_node("finalize", ops.finalize)
            graph.add_edge(START, "retrieve")
            graph.add_conditional_edges("retrieve", ops.after_retrieve, ["prepare_context", "finalize"])
            graph.add_conditional_edges("prepare_context", ops.after_prepare, ["construct_answer", "finalize"])
            graph.add_conditional_edges("construct_answer", ops.after_construct, ["validate_output", "finalize"])
            graph.add_conditional_edges("validate_output", ops.after_validate, ["construct_answer", "finalize"])
            graph.add_edge("finalize", END)
            self._compiled = graph.compile(checkpointer=None, store=None)

    def run(self, query):
        from langchain_core.runnables.config import set_config_context
        state = self.operations.initial_state(query)
        # An empty per-call callback list alone still merges inherited callbacks.
        # Run in a fresh child config context, restoring the caller's context on exit.
        with set_config_context({"callbacks": [], "tags": [], "metadata": {}}) as isolated:
            return isolated.run(self._run_isolated, state)

    def _run_isolated(self, state):
        from langgraph.errors import GraphRecursionError
        # No caller RunnableConfig/callbacks, checkpoint IDs, external tracing or resume input.
        with self._tracing_context(enabled=False, parent=False, inherit_parent_tags_and_metadata=False):
            try:
                for snapshot in self._compiled.stream(state, stream_mode="values", config={
                        "recursion_limit": self.operations.budgets.graph_step_limit, "callbacks": []}):
                    state = snapshot
                if state["result"] is not None:
                    return state["result"]
                return self.operations.framework_failure(state, "workflow_error")
            except GraphRecursionError:
                return self.operations.framework_failure(state, "graph_step_limit")
            except Exception:
                return self.operations.framework_failure(state, "workflow_error")
