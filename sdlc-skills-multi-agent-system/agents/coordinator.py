import logging
from typing import Optional, List, Callable
from google.adk import Agent
from config import FLASH_MODEL, get_genai_client
from session.session_manager import SessionManager
from session import active_session
from memory.memory_manager import MemoryManager
from workflow.planner import Planner, SprintPlan
from workflow.executor import Executor
from workflow.adk_runner import run_agent, get_runner_manager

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

        db = self.session_manager.get_db()
        from session.models import Task
        
        all_tasks = db.query(Task).filter(Task.sprint_id == sprint_id).all()
        completed_titles = {t.title for t in all_tasks if t.status == 'COMPLETED'}

        # Evaluate pending tasks DAG dependencies
        ready_tasks = []
        waiting_tasks = []
        for t in all_tasks:
            if t.status in ('PENDING', 'WAITING_DEPENDENCY'):
                deps = []
                if t.depends_on:
                    try:
                        deps = json.loads(t.depends_on) if isinstance(t.depends_on, str) else t.depends_on
                    except Exception:
                        deps = [x.strip() for x in t.depends_on.split(",") if x.strip()]

                # Check if all dependencies are satisfied
                if all(dep in completed_titles for dep in deps):
                    ready_tasks.append(t)
                else:
                    t.status = 'WAITING_DEPENDENCY'
                    waiting_tasks.append(t)
                    if event_callback:
                        try:
                            event_callback("STATUS_CHANGE", {"task_id": t.id, "title": t.title, "status": "WAITING_DEPENDENCY"})
                        except Exception:
                            pass
        db.commit()

        if not ready_tasks:
            remaining_count = len([t for t in all_tasks if t.status not in ('COMPLETED', 'FAILED')])
            if remaining_count == 0:
                self.session_manager.update_sprint_status(sprint_id, 'COMPLETED')
                return "🎉 All tasks in the sprint are completed!"
            return f"⏳ {len(waiting_tasks)} task(s) are waiting on dependencies to complete."

        # Execute ready tasks (in parallel if multiple tasks are ready)
        import concurrent.futures
        results = []

        def _run_single_task(task_obj):
            completed_tasks = db.query(Task).filter(
                Task.sprint_id == sprint_id,
                Task.status == 'COMPLETED'
            ).order_by(Task.sequence.asc()).all()

            context_parts = []
            for ct in completed_tasks:
                context_parts.append(f"Output of previous task '{ct.title}' ({ct.agent}):\n{ct.output}")

            context_text = "\n\n".join(context_parts)
            return task_obj.title, task_obj.agent, self.executor.execute_task(sprint_id, task_obj.id, context_text, event_callback=event_callback)

        with concurrent.futures.ThreadPoolExecutor(max_workers=min(len(ready_tasks), 4)) as executor:
            future_to_task = {executor.submit(_run_single_task, t): t for t in ready_tasks}
            for future in concurrent.futures.as_completed(future_to_task):
                t_title, t_agent, output = future.result()
                results.append(f"### ✅ Completed Task: **{t_title}** (`{t_agent}`)\n\n{output}")

        response = "\n\n---\n\n".join(results)
        
        # Check remaining tasks in sprint
        db.expire_all()
        all_tasks_after = db.query(Task).filter(Task.sprint_id == sprint_id).all()
        pending_remaining = [t for t in all_tasks_after if t.status in ('PENDING', 'WAITING_DEPENDENCY')]
        
        if pending_remaining:
            response += f"\n\n*There are {len(pending_remaining)} task(s) remaining. Send **'run next'** to continue.*"
        else:
            self.session_manager.update_sprint_status(sprint_id, 'COMPLETED')
            response += "\n\n🎉 All tasks are complete! The sprint is officially finished."

        return response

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
        self.session_manager.handle_approval(request_id, False, feedback)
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
        
        report += "| Task Title | Assigned Agent | Status |\n"
        report += "| --- | --- | --- |\n"
        for t in state.tasks:
            report += f"| {t.title} | `{t.agent}` | `{t.status}` |\n"
            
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
