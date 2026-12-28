CREATE INDEX IF NOT EXISTS tasks_history ON tasks (started_at DESC, task_id ASC);
CREATE INDEX IF NOT EXISTS actions_history ON actions (task_id, created_at, action_order);
