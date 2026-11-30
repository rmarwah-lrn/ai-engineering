import type { QueueRun, TodoStatus } from "./api";
import { cost } from "./format";

const todoLabels: Record<TodoStatus, string> = {
  to_do: "To do",
  in_progress: "In progress",
  done: "Done",
  left_for_handler: "Left for a handler",
};

const runLabels: Record<QueueRun["status"], string> = {
  running: "Running",
  finished: "Finished",
  failed: "Failed",
};

export function TodoList({ run }: Readonly<{ run: QueueRun | null }>) {
  if (!run) {
    return (
      <section className="panel" aria-label="The agent's to-do list">
        <h2>The agent's to-do list</h2>
        <p>
          The agent has not run the queue yet. Start a run with{" "}
          <code>uv run -m agent --limit 5</code>.
        </p>
      </section>
    );
  }
  const done = run.todos.filter((todo) => todo.status === "done").length;
  return (
    <section className="panel" aria-label="The agent's to-do list">
      <h2>
        The agent's to-do list{" "}
        <span className={`badge run-${run.status}`}>
          {runLabels[run.status]}
        </span>
      </h2>
      <p className="muted">
        Run {run.run_id} · {run.implementation}, {run.model} · up to {run.cap}{" "}
        claims · {done} of {run.todos.length} done
        {run.status === "running" ? "" : ` · queue agent ${cost(run.cost)}`}
      </p>
      {run.todos.length === 0 ? (
        <p>The agent is planning its work.</p>
      ) : (
        <ol className="todos">
          {run.todos.map((todo) => (
            <li key={todo.claim_id}>
              <span className={`badge todo-${todo.status}`}>
                {todoLabels[todo.status]}
              </span>
              <a className="mono" href={`#/claims/${todo.claim_id}`}>
                {todo.claim_id}
              </a>
              <span>{todo.text}</span>
            </li>
          ))}
        </ol>
      )}
      {run.summary && <p className="run-summary">{run.summary}</p>}
    </section>
  );
}
