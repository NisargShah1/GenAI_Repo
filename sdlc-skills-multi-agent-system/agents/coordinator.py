import logging
import json
import concurrent.futures
from typing import Optional, List, Callable
from google.adk import Agent
from config import FLASH_MODEL, get_genai_client
from session.session_manager import SessionManager
from session import active_session
from memory.memory_manager import MemoryManager
from workflow.planner import Planner, SprintPlan
from workflow.executor import Executor
from workflow.adk_runner import run_agent, get_runner_manager
from workflow.stages import STAGE_PREREQUISITES, default_stage_for_agent

logger = logging.getLogger("skillforge.agents.coordinator")

class Coordinator:
    def __init__(self, skip_restore: bool = False):
        # Initialize database and managers
        self.session_manager = SessionManager()
        self.memory_manager = MemoryManager(self.session_manager)
        self.planner = Planner()
        self.executor = Executor(self.session_manager, self.memory_manager)
        
        # Link shared active session references
        active_session.session_manager = self.session_manager
        
        # Only restore if not explicitly skipped (for manual reset)
        if not skip_restore and active_session.active_sprint_id is None:
            self.restore_active_sprint()

    def restore_active_sprint(self):
        """Find the latest incomplete sprint and set it as active."""
        db = self.session_manager.get_db()
        from session.models import Sprint
        sprint = db.query(Sprint).filter(Sprint.status != 'COMPLETED').order_by(Sprint.created_at.desc()).first()
        if sprint:
            active_session.active_sprint_id = sprint.id
            logger.info(f"Restored active sprint ID: {sprint.id}")

    def reset_session(self):
        """Manually reset the active session."""
        sprint_id = active_session.active_sprint_id
        if sprint_id is not None:
            get_runner_manager().clear_session(sprint_id)
        active_session.active_sprint_id = None
        logger.info("Session manually reset by user")

    def chat(self, message: str) -> str:
        """
        Main entry point for handling user messages.
        """
        sprint_id = active_session.active_sprint_id
        
        # 1. No active sprint: treat message as a new requirement specification
        if sprint_id is None:
            return self.start_new_sprint(message)

        # 2. Check for commands
        msg_clean = message.strip().lower()
        if msg_clean in ("run next", "execute next", "next", "run"):
            return self.execute_next_pending_task()
            
        if msg_clean == "status":
            return self.get_sprint_status_report()

        if msg_clean in ("reset", "clear"):
            get_runner_manager().clear_session(sprint_id)
            active_session.active_sprint_id = None
            return "Cleared active sprint session. You can now input a new requirement."

        # 3. Otherwise, treat as general chat conversation within the sprint
        return self.handle_general_sprint_chat(message)

    def start_new_sprint(self, requirement: str) -> str:
        """
        Parse requirement, generate sprint plan, and initialize DB.
        """
        # Save sprint
        sprint_id = self.session_manager.create_sprint(requirement)
        active_session.active_sprint_id = sprint_id
        
        # Save to memory
        self.memory_manager.add_chat_message(sprint_id, 'user', requirement)
        self.memory_manager.save_decision(sprint_id, f"Sprint initiated for requirement: {requirement[:100]}...")

        # Generate structured plan using Planner
        try:
            plan: SprintPlan = self.planner.generate_plan(requirement, sprint_id=sprint_id)
            
            # Commit tasks to DB
            for idx, task_plan in enumerate(plan.tasks):
                self.session_manager.add_task(
                    sprint_id=sprint_id,
                    title=task_plan.title,
                    agent=task_plan.agent,
                    description=task_plan.description,
                    skills_needed=task_plan.skills_needed,
                    sequence=idx,
                    stage=getattr(task_plan, 'stage', None),
                    depends_on=getattr(task_plan, 'depends_on', None)
                )
                
            self.session_manager.update_sprint_status(sprint_id, 'IN_PROGRESS')
            
            # Formulate response markdown
            response = f"### 🚀 New Sprint Initiated: **{plan.sprint_title}**\n\n"
            response += "The coordinator has created the following SDLC sprint plan:\n\n"
            response += "| Seq | Task Title | Stage | Assigned Agent | Depends On | Skills Needed |\n"
            response += "| --- | --- | --- | --- | --- | --- |\n"
            for idx, t in enumerate(plan.tasks):
                skills_str = ", ".join(t.skills_needed)
                deps_str = ", ".join(t.depends_on) if getattr(t, 'depends_on', None) else "None (Parallel)"
                stage_str = getattr(t, 'stage', 'CODING')
                response += f"| {idx+1} | {t.title} | `{stage_str}` | `{t.agent}` | *{deps_str}* | *{skills_str}* |\n"
                
            response += "\nTo start executing, send **'run next'** or click the execute button."
            return response
            
        except Exception as e:
            logger.error(f"Error generating plan: {e}")
            active_session.active_sprint_id = None
            return f"Failed to generate sprint plan: {e}. Please try again."

    def execute_next_pending_task(self, event_callback: Optional[Callable] = None) -> str:
        """
        Locates ready pending tasks (whose dependencies are met) and executes them concurrently.
        """
        sprint_id = active_session.active_sprint_id
        if not sprint_id:
            return "No active sprint session found."

        ready_tasks = self._resolve_ready_tasks(sprint_id, event_callback)

        if not ready_tasks:
            db = self.session_manager.get_db()
            from session.models import Task
            all_tasks = db.query(Task).filter(Task.sprint_id == sprint_id).all()
            remaining_count = len([t for t in all_tasks if t.status not in ('COMPLETED', 'FAILED', 'REJECTED')])
            if remaining_count == 0:
                self.session_manager.update_sprint_status(sprint_id, 'COMPLETED')
                return "🎉 All tasks in the sprint are completed!"
            return self._deadlock_message(all_tasks)

        results = []

        def _run_single_task(task_id):
            db = self.session_manager.get_db()
            from session.models import Task
            task_obj = db.query(Task).filter(Task.id == task_id).first()
            completed_tasks = db.query(Task).filter(
                Task.sprint_id == sprint_id, Task.status == 'COMPLETED'
            ).order_by(Task.sequence.asc()).all()
            context_text = "\n\n".join(
                f"Output of previous task '{ct.title}' ({ct.agent}):\n{ct.output}"
                for ct in completed_tasks
            )
            try:
                output = self.executor.execute_task(sprint_id, task_id, context_text, event_callback=event_callback)
                return task_obj.title, task_obj.agent, output, None
            except Exception as exc:
                task_obj.status = "FAILED"
                db.commit()
                self._emit_status(event_callback, task_obj, "FAILED")
                return task_obj.title, task_obj.agent, "", exc
            finally:
                self.session_manager.Session.remove()

        with concurrent.futures.ThreadPoolExecutor(max_workers=min(len(ready_tasks), 4)) as pool:
            future_to_task = {pool.submit(_run_single_task, t.id): t for t in ready_tasks}
            for future in concurrent.futures.as_completed(future_to_task):
                task = future_to_task[future]
                t_title, t_agent, output, error = future.result()
                if error:
                    results.append(f"### ❌ Failed Task: **{t_title}** (`{t_agent}`)\n\n{error}")
                else:
                    results.append(f"### ✅ Completed Task: **{t_title}** (`{t_agent}`)\n\n{output}")

        response = "\n\n---\n\n".join(results)
        
        # Check remaining tasks in sprint
        db = self.session_manager.get_db()
        from session.models import Task
        db.expire_all()
        all_tasks_after = db.query(Task).filter(Task.sprint_id == sprint_id).all()
        pending_remaining = [t for t in all_tasks_after if t.status in ('PENDING', 'WAITING_DEPENDENCY', 'IN_PROGRESS')]
        
        if pending_remaining:
            response += f"\n\n*There are {len(pending_remaining)} task(s) remaining. Send **'run next'** to continue.*"
        else:
            self.session_manager.update_sprint_status(sprint_id, 'COMPLETED')
            response += "\n\n🎉 All tasks are complete! The sprint is officially finished."

        return response

    def _resolve_ready_tasks(self, sprint_id: int, event_callback: Optional[Callable] = None):
        """Resolve explicit and lifecycle-stage dependencies for one sprint."""
        db = self.session_manager.get_db()
        from session.models import Task
        tasks = db.query(Task).filter(Task.sprint_id == sprint_id).all()
        by_title = {t.title.strip().casefold(): t for t in tasks}
        by_id = {str(t.id): t for t in tasks}
        completed = {t.id for t in tasks if t.status == "COMPLETED"}
        ready = []
        for task in tasks:
            if task.status not in ("PENDING", "WAITING_DEPENDENCY"):
                continue
            stage = (task.stage or default_stage_for_agent(task.agent)).upper()
            if not task.stage:
                task.stage = stage
            raw_deps = task.depends_on
            if isinstance(raw_deps, str):
                try:
                    deps = json.loads(raw_deps) if raw_deps.strip().startswith("[") else [x.strip() for x in raw_deps.split(",") if x.strip()]
                except (TypeError, ValueError):
                    deps = [x.strip() for x in raw_deps.split(",") if x.strip()]
            else:
                deps = raw_deps or []
            explicit_ok = True
            for dep in deps:
                dep_task = by_id.get(str(dep).strip()) or by_title.get(str(dep).strip().casefold())
                if dep_task is None or dep_task.id not in completed:
                    explicit_ok = False
                    break
            prereq_stages = STAGE_PREREQUISITES.get(stage, [])
            stage_ok = all(
                other.id in completed
                for other in tasks
                if (other.stage or default_stage_for_agent(other.agent)).upper() in prereq_stages
            )
            if explicit_ok and stage_ok:
                ready.append(task)
            else:
                transitioned = task.status != "WAITING_DEPENDENCY"
                if transitioned:
                    task.status = "WAITING_DEPENDENCY"
                    self._emit_status(event_callback, task, "WAITING_DEPENDENCY")
        db.commit()
        return ready

    @staticmethod
    def _emit_status(event_callback, task, status):
        if event_callback:
            try:
                event_callback("STATUS_CHANGE", {"task_id": task.id, "title": task.title, "status": status})
            except Exception:
                pass

    @staticmethod
    def _deadlock_message(tasks):
        unresolved = [t.title for t in tasks if t.status in ("PENDING", "WAITING_DEPENDENCY")]
        return "⛔ DAG halted: no runnable tasks remain. Unresolved dependencies, an unknown dependency title, or a dependency cycle affects: " + ", ".join(unresolved)

    def execute_sprint_dag(self, event_callback: Optional[Callable] = None, max_workers: int = 4) -> str:
        """Execute all runnable sprint tasks, dynamically releasing dependents."""
        sprint_id = active_session.active_sprint_id
        if not sprint_id:
            return "No active sprint session found."
        results = []
        running = {}

        def run_task(task_id):
            db = self.session_manager.get_db()
            from session.models import Task
            task = db.query(Task).filter(Task.id == task_id).first()
            completed = db.query(Task).filter(Task.sprint_id == sprint_id, Task.status == "COMPLETED").all()
            context = "\n\n".join(f"Output of previous task '{t.title}' ({t.agent}):\n{t.output}" for t in completed)
            try:
                output = self.executor.execute_task(sprint_id, task_id, context, event_callback=event_callback)
                return task.title, task.agent, output, None
            except Exception as exc:
                task.status = "FAILED"
                db.commit()
                self._emit_status(event_callback, task, "FAILED")
                return task.title, task.agent, "", exc
            finally:
                self.session_manager.Session.remove()

        with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as pool:
            while True:
                ready = self._resolve_ready_tasks(sprint_id, event_callback)
                for task in ready:
                    if task.id not in running:
                        task.status = "IN_PROGRESS"
                        self.session_manager.get_db().commit()
                        self._emit_status(event_callback, task, "IN_PROGRESS")
                        running[task.id] = pool.submit(run_task, task.id)
                if running:
                    done, _ = concurrent.futures.wait(
                        list(running.values()), return_when=concurrent.futures.FIRST_COMPLETED
                    )
                    for future in done:
                        task_id = next(key for key, value in running.items() if value is future)
                        del running[task_id]
                        title, agent, output, error = future.result()
                        if error:
                            results.append(f"### ❌ Failed Task: **{title}** (`{agent}`)\n\n{error}")
                        else:
                            results.append(f"### ✅ Completed Task: **{title}** (`{agent}`)\n\n{output}")
                    continue
                db = self.session_manager.get_db()
                from session.models import Task
                tasks = db.query(Task).filter(Task.sprint_id == sprint_id).all()
                incomplete = [t for t in tasks if t.status not in ("COMPLETED", "FAILED", "REJECTED")]
                if not incomplete:
                    self.session_manager.update_sprint_status(sprint_id, "COMPLETED")
                    break
                results.append(self._deadlock_message(tasks))
                break
        return "\n\n---\n\n".join(results) or "No tasks were runnable."

    def approve_and_execute(self, request_id: int) -> str:
        """Mark an approval request APPROVED and actually run the pending action.

        Approving alone only flips the DB status; the file/command/commit side
        effect is performed here by re-invoking the underlying tool.
        """
        import json
        from session.models import ApprovalRequest
        from tools.dispatch import execute_approved_action

        db = self.session_manager.get_db()
        req = db.query(ApprovalRequest).filter(ApprovalRequest.id == request_id).first()
        if not req:
            return "Approval request not found."

        tool_name = req.tool_name
        arguments = json.loads(req.arguments)

        self.session_manager.handle_approval(request_id, True)
        return execute_approved_action(tool_name, arguments)

    def reject_action(self, request_id: int, feedback: str = "") -> str:
        """Mark an approval request REJECTED with optional feedback."""
        db = self.session_manager.get_db()
        from session.models import ApprovalRequest
        req = db.query(ApprovalRequest).filter(ApprovalRequest.id == request_id).first()
        self.session_manager.handle_approval(request_id, False, feedback)
        if req and feedback.strip():
            self.memory_manager.save_feedback(req.sprint_id, feedback.strip())
        return "Rejected."

    def get_sprint_status_report(self) -> str:
        """
        Generate a status report of the active sprint.
        """
        sprint_id = active_session.active_sprint_id
        if not sprint_id:
            return "No active sprint session."

        state = self.session_manager.load_sprint_state(sprint_id)
        if not state:
            return "Sprint state could not be loaded."

        report = f"### 📊 Sprint Status: Sprint ID {sprint_id}\n"
        report += f"**Requirement:** {state.requirement[:120]}...\n"
        report += f"**Sprint Status:** `{state.status}`\n\n"
        
        report += "| Task Title | Stage | Depends On | Assigned Agent | Status |\n"
        report += "| --- | --- | --- | --- | --- |\n"
        for t in state.tasks:
            report += f"| {t.title} | `{t.stage}` | `{', '.join(t.depends_on) or 'None'}` | `{t.agent}` | `{t.status}` |\n"
            
        return report

    def handle_general_sprint_chat(self, message: str) -> str:
        """
        Handle standard user messages using chat agent and active context.
        """
        sprint_id = active_session.active_sprint_id
        
        # Save message to short-term memory
        self.memory_manager.add_chat_message(sprint_id, 'user', message)
        
        # Retrieve context (including past summary)
        context = self.memory_manager.get_active_chat_context(sprint_id)
        
        # Prepare system instructions for a helpful assistant agent
        system_instruction = (
            "You are a helpful Software Development Assistant. "
            "Help the user complete their active sprint. Discuss designs, code suggestions, "
            "or review feedback based on the current sprint."
        )
        
        adk_agent = Agent(
            name="Assistant",
            model=FLASH_MODEL,
            instruction=system_instruction
        )
        
        # Format history as string input for the agent
        chat_history_str = ""
        for item in context:
            chat_history_str += f"{item['role'].upper()}: {item['content']}\n\n"
            
        prompt = f"{chat_history_str}User's new message: {message}"
        
        try:
            reply = run_agent(adk_agent, prompt, sprint_id=sprint_id)
            
            # Save reply to memory
            self.memory_manager.add_chat_message(sprint_id, 'assistant', reply)
            
            # Check for context pruning
            client = get_genai_client()
            self.memory_manager.summarize_and_prune(sprint_id, client)
            
            return reply
        except Exception as e:
            return f"Error: {e}"
