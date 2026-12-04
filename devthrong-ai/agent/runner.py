import os
import re
import json
import inspect
import concurrent.futures
from typing import List, Dict, Any, Generator, Callable, Optional, get_origin, get_args, Union
from dataclasses import dataclass

import config
from .adk_agent import get_available_tools, AGENT_SYSTEM_INSTRUCTION


@dataclass
class AgentEvent:
    type: str  # "status", "reasoning", "tool_call", "tool_result", "content", "final_answer", "error"
    data: Any
    tool_name: Optional[str] = None
    tool_args: Optional[Dict[str, Any]] = None
    tool_call_id: Optional[str] = None


class AgentRunner:
    def __init__(
        self,
        model_name: Optional[str] = None,
        workspace_dir: Optional[str] = None,
        system_instruction: Optional[str] = None,
        extra_context: Optional[str] = None,
    ):
        self.model_name = model_name or config.DEFAULT_OLLAMA_MODEL
        self.workspace_dir = workspace_dir or config.DEFAULT_WORKSPACE_DIR
        self.system_instruction = system_instruction or AGENT_SYSTEM_INSTRUCTION
        self.extra_context = extra_context
        self.tools_map: Dict[str, Callable] = {
            tool.__name__: tool for tool in get_available_tools()
        }
        self.tool_schemas = self._build_tool_schemas()

    def _extract_reasoning_and_content(
        self,
        message: Any,
        choice: Any = None,
        is_tool_call: bool = False,
    ) -> tuple[Optional[str], str]:
        """
        Extract reasoning and user-visible content from different LLM formats.
        """
        reasoning_parts = []

        # Explicit reasoning fields.
        for attr in ("reasoning_content", "thought", "reasoning"):
            val = (
                getattr(message, attr, None)
                if hasattr(message, attr)
                else (message.get(attr) if isinstance(message, dict) else None)
            )
            if not val and choice:
                val = getattr(choice, attr, None) if hasattr(choice, attr) else None
            if isinstance(val, str) and val.strip():
                reasoning_parts.append(val.strip())
                break

        raw_content = (
            getattr(message, "content", "")
            if hasattr(message, "content")
            else (message.get("content", "") if isinstance(message, dict) else "")
        )
        raw_content = raw_content or ""

        think_pattern = re.compile(
            r"<(?:think|thought|reasoning)>(.*?)(?:</(?:think|thought|reasoning)>|$)",
            re.DOTALL | re.IGNORECASE,
        )

        for match in think_pattern.findall(raw_content):
            if match.strip():
                reasoning_parts.append(match.strip())

        cleaned_content = think_pattern.sub("", raw_content).strip()

        if is_tool_call and cleaned_content:
            reasoning_parts.append(cleaned_content)
            cleaned_content = ""

        seen = set()
        deduped = []
        for item in reasoning_parts:
            if item and item not in seen:
                seen.add(item)
                deduped.append(item)

        combined = "\n\n".join(deduped) if deduped else None
        return combined, cleaned_content

    @staticmethod
    def _python_type_to_json_type(annotation: Any) -> str:
        """
        Convert common Python annotations to JSON-schema primitive types.
        Handles Optional[T]/Union[T, None].
        """
        if annotation is inspect.Parameter.empty:
            return "string"

        origin = get_origin(annotation)
        args = get_args(annotation)

        # Optional[T] / Union[T, None].
        if origin is Union:
            non_none = [arg for arg in args if arg is not type(None)]
            if len(non_none) == 1:
                return AgentRunner._python_type_to_json_type(non_none[0])

        if annotation is Any:
            return "string"

        if annotation is str:
            return "string"
        if annotation is int:
            return "integer"
        if annotation is bool:
            return "boolean"
        if annotation is float:
            return "number"

        if origin is list or annotation is list or annotation is List[str]:
            return "array"

        if origin is dict or annotation is dict:
            return "object"

        return "string"

    @staticmethod
    def _python_type_to_json_schema(annotation: Any) -> Dict[str, Any]:
        """
        Build a JSON-schema fragment for an annotation, including the element
        type of list parameters so models know what to put in an array.
        """
        json_type = AgentRunner._python_type_to_json_type(annotation)
        schema: Dict[str, Any] = {"type": json_type}

        if json_type != "array":
            return schema

        inner = annotation
        if get_origin(inner) is Union:
            non_none = [arg for arg in get_args(inner) if arg is not type(None)]
            if len(non_none) == 1:
                inner = non_none[0]

        item_args = get_args(inner)
        schema["items"] = (
            {"type": AgentRunner._python_type_to_json_type(item_args[0])}
            if item_args
            else {"type": "string"}
        )
        return schema

    @staticmethod
    def _extract_param_docs(doc: str, sig: inspect.Signature) -> Dict[str, str]:
        """
        Extract simple `param: description` entries from tool docstrings.

        Supports both compact docstrings and an Args section.
        """
        param_docs: Dict[str, str] = {}
        current_param: Optional[str] = None

        for raw_line in doc.splitlines():
            line = raw_line.strip()

            if not line:
                continue

            # Section headers end the previous parameter description.
            if line.rstrip(":") in {
                "Args",
                "Arguments",
                "Params",
                "Parameters",
                "Returns",
                "Return",
                "Raises",
                "Example",
                "Examples",
                "Notes",
            }:
                current_param = None
                continue

            # Ignore section bullets such as operation values.
            match = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)\s*:\s*(.*)$", line)
            if match:
                name, description = match.groups()
                if name in sig.parameters:
                    current_param = name
                    param_docs[name] = description.strip()
                else:
                    current_param = None
                continue

            # Continue a wrapped parameter description.
            if current_param and line:
                param_docs[current_param] = (
                    param_docs[current_param] + " " + line
                ).strip()

        return param_docs

    def _build_tool_schemas(self) -> List[Dict[str, Any]]:
        """
        Convert Python callables into OpenAI-compatible tool definitions.

        Each parameter gets a JSON type and description. Optional annotations
        such as Optional[int] are unwrapped to their underlying JSON type.
        """
        schemas: List[Dict[str, Any]] = []

        for name, func in self.tools_map.items():
            sig = inspect.signature(func)
            doc = inspect.getdoc(func) or f"Function {name}."
            description = doc.split("\n\n")[0].strip() or f"Function {name}."
            param_docs = self._extract_param_docs(doc, sig)

            properties: Dict[str, Dict[str, Any]] = {}
            required: List[str] = []

            for param_name, param in sig.parameters.items():
                if param.kind in (
                    inspect.Parameter.VAR_POSITIONAL,
                    inspect.Parameter.VAR_KEYWORD,
                ):
                    continue

                param_schema = self._python_type_to_json_schema(param.annotation)
                param_schema["description"] = param_docs.get(
                    param_name, f"Parameter `{param_name}`."
                )

                if param.default is inspect.Parameter.empty:
                    required.append(param_name)
                elif (
                    param.default is not None
                    and "default" not in param_schema["description"].lower()
                ):
                    param_schema["description"] += f" Default: {param.default!r}."

                properties[param_name] = param_schema

            schemas.append(
                {
                    "type": "function",
                    "function": {
                        "name": name,
                        "description": description,
                        "parameters": {
                            "type": "object",
                            "properties": properties,
                            "required": required,
                        },
                    },
                }
            )

        return schemas

    @staticmethod
    def _parse_tool_arguments(raw_args: Any) -> tuple[Dict[str, Any], str]:
        """
        Parse tool arguments into a dictionary and normalized JSON string.
        """
        if isinstance(raw_args, dict):
            return raw_args, json.dumps(raw_args, ensure_ascii=False)

        if not isinstance(raw_args, str) or not raw_args.strip():
            return {}, "{}"

        raw_str = raw_args.strip()

        # Standard JSON.
        try:
            parsed = json.loads(raw_str)
            if isinstance(parsed, dict):
                return parsed, json.dumps(parsed, ensure_ascii=False)

            # Some adapters double-encode JSON.
            if isinstance(parsed, str):
                inner = json.loads(parsed)
                if isinstance(inner, dict):
                    return inner, json.dumps(inner, ensure_ascii=False)
        except (json.JSONDecodeError, TypeError, ValueError):
            pass

        # First valid JSON object, useful for duplicated/trailing chunks.
        try:
            decoder = json.JSONDecoder()
            parsed, _ = decoder.raw_decode(raw_str)
            if isinstance(parsed, dict):
                return parsed, json.dumps(parsed, ensure_ascii=False)
        except (json.JSONDecodeError, TypeError, ValueError):
            pass

        # Last-resort extraction of an object from surrounding text.
        try:
            match = re.search(r"(\{.*\})", raw_str, re.DOTALL)
            if match:
                decoder = json.JSONDecoder()
                parsed, _ = decoder.raw_decode(match.group(1))
                if isinstance(parsed, dict):
                    return parsed, json.dumps(parsed, ensure_ascii=False)
        except (json.JSONDecodeError, TypeError, ValueError):
            pass

        return {}, "{}"

    def _merge_streamed_tool_name(self, current: str, incoming: str) -> str:
        """
        Safely combine streamed function-name fragments.

        Critical rule: never manufacture a name by concatenating two complete
        tool names. A concatenated value is accepted only if it is a registered
        tool. This prevents values such as
        `list_directorysearch_and_count`.
        """
        incoming = (incoming or "").strip()
        current = (current or "").strip()

        if not incoming:
            return current

        if not current:
            return incoming

        if incoming == current:
            return current

        # A complete valid tool name wins over a partial/duplicate value.
        if incoming in self.tools_map:
            return incoming

        if current in self.tools_map:
            # Only replace a valid current name if the incoming value is a
            # registered tool. Otherwise keep the valid current name.
            return current

        # Both may be partial fragments of one tool name.
        combined = current + incoming
        if combined in self.tools_map:
            return combined

        # Handle adapters that progressively send a longer prefix.
        if incoming.startswith(current):
            return incoming

        if current.startswith(incoming):
            return current

        # Never invent a new name from unrelated fragments.
        return current

    @staticmethod
    def _truncate_tool_content(content: str, limit: Optional[int] = None) -> str:
        """
        Bound a tool-result payload so oversized outputs cannot blow past the
        model context window (which makes Ollama prune the user query).
        """
        max_chars = limit or config.MAX_TOOL_RESULT_CHARS
        if len(content) <= max_chars:
            return content
        return (
            content[:max_chars]
            + f"\n...[truncated {len(content) - max_chars} characters]"
        )

    @staticmethod
    def _is_lost_user_query_error(error: Exception) -> bool:
        """
        Detect Ollama's "no user query found in messages" failure, raised by
        qwen3.x chat templates when server-side pruning drops the user query.
        """
        return "no user query found" in str(error).lower()

    def _compact_conversation(
        self,
        conversation: List[Dict[str, Any]],
        tool_limit: int,
    ) -> List[Dict[str, Any]]:
        """
        Shrink conversation history so it fits the context window: truncate
        tool results harder and keep only system messages plus the turns from
        the last user query onward.
        """
        last_user_index = -1
        for index, message in enumerate(conversation):
            if message.get("role") == "user":
                last_user_index = index

        compacted: List[Dict[str, Any]] = []
        for index, message in enumerate(conversation):
            role = message.get("role")
            if role == "system" or index >= last_user_index:
                if role == "tool":
                    message = dict(message)
                    message["content"] = self._truncate_tool_content(
                        message.get("content", ""), tool_limit
                    )
                compacted.append(message)
        return compacted

    @staticmethod
    def _normalize_tool_call_id(
        raw_id: Optional[str],
        index: int,
        iteration: int,
    ) -> str:
        return raw_id or f"call_{iteration}_{index}"

    def _build_parsed_tool_calls(
        self,
        tool_calls_dict: Dict[int, Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        """
        Validate, parse, and order streamed tool calls.
        Invalid/unknown tool names are not sent back to the model.
        """
        parsed: List[Dict[str, Any]] = []

        for index in sorted(tool_calls_dict):
            tc_info = tool_calls_dict[index]
            func_name = (tc_info.get("name") or "").strip()

            if not func_name:
                continue

            if func_name not in self.tools_map:
                # Unknown model-generated tool name. Keep it out of the
                # assistant tool_calls message rather than poisoning history.
                continue

            args_dict, sanitized_json = self._parse_tool_arguments(
                tc_info.get("arguments", "")
            )

            parsed.append(
                {
                    "id": tc_info["id"],
                    "name": func_name,
                    "args": args_dict,
                    "sanitized_json": sanitized_json,
                    "_index": index,
                }
            )

        return parsed

    def run_turn(
        self,
        messages: List[Dict[str, str]],
        max_iterations: int = 15,
        extra_context: Optional[str] = None,
    ) -> Generator[AgentEvent, None, str]:
        """
        Execute a multi-step reasoning/tool-use turn.

        Multiple independent tool calls returned by one model response are
        executed concurrently, while their results are returned to the model
        in the original tool-call order. `extra_context` (for example knowledge
        graph excerpts) is prepended as an extra system message.
        """
        import litellm

        if "ollama" in self.model_name.lower():
            litellm.api_base = config.OLLAMA_BASE_URL

        conversation: List[Dict[str, Any]] = [
            {"role": "system", "content": self.system_instruction}
        ]

        retrieved_context = extra_context or self.extra_context
        if retrieved_context:
            conversation.append({"role": "system", "content": retrieved_context})

        for message in messages:
            if message.get("role") == "tool":
                message = dict(message)
                message["content"] = self._truncate_tool_content(
                    message.get("content", "")
                )
            conversation.append(message)

        yield AgentEvent(
            type="status",
            data=f"Thinking with model: {self.model_name}...",
        )

        final_response = ""
        iteration = 0
        compaction_retries = 0
        is_ollama = "ollama" in self.model_name.lower()

        completion_kwargs: Dict[str, Any] = {}
        if is_ollama:
            completion_kwargs["api_base"] = config.OLLAMA_BASE_URL
            # Ollama defaults to a small context window and silently
            # prunes messages (including the user query) beyond it.
            completion_kwargs["num_ctx"] = config.OLLAMA_NUM_CTX
        elif self.model_name.lower().startswith("vertex_ai/"):
            # Vertex AI auth: service-account JSON key file plus
            # project id, both taken from the environment.
            completion_kwargs["vertex_project"] = config.GOOGLE_CLOUD_PROJECT
            completion_kwargs["vertex_location"] = config.VERTEX_LOCATION
            if config.GOOGLE_APPLICATION_CREDENTIALS:
                completion_kwargs["vertex_credentials"] = (
                    config.GOOGLE_APPLICATION_CREDENTIALS
                )

        while iteration < max_iterations:
            iteration += 1

            try:
                response_stream = litellm.completion(
                    model=self.model_name,
                    messages=conversation,
                    tools=self.tool_schemas or None,
                    tool_choice="auto" if self.tool_schemas else None,
                    temperature=0.2,
                    stream=True,
                    **completion_kwargs,
                )

                tool_calls_dict: Dict[int, Dict[str, Any]] = {}
                accumulated_reasoning = ""
                accumulated_content = ""
                in_think_tag = False
                streamed_reasoning_len = 0

                for chunk in response_stream:
                    if not getattr(chunk, "choices", None):
                        continue

                    delta = chunk.choices[0].delta

                    # Reasoning stream.
                    r_token = (
                        getattr(delta, "reasoning_content", None)
                        or getattr(delta, "thought", None)
                    )
                    if r_token:
                        accumulated_reasoning += r_token
                        yield AgentEvent(
                            type="reasoning_chunk",
                            data=r_token,
                        )

                    # Content stream.
                    c_token = getattr(delta, "content", None)
                    if c_token:
                        accumulated_content += c_token

                        if (
                            "<think>" in accumulated_content
                            and "</think>" not in accumulated_content
                        ):
                            in_think_tag = True
                            think_content = accumulated_content.split(
                                "<think>", 1
                            )[1]
                            new_r = think_content[streamed_reasoning_len:]
                            if new_r:
                                streamed_reasoning_len += len(new_r)
                                accumulated_reasoning += new_r
                                yield AgentEvent(
                                    type="reasoning_chunk",
                                    data=new_r,
                                )

                        elif (
                            "</think>" in accumulated_content
                            and in_think_tag
                        ):
                            in_think_tag = False
                            think_content = (
                                accumulated_content.split("<think>", 1)[1]
                                .split("</think>", 1)[0]
                            )
                            new_r = think_content[streamed_reasoning_len:]
                            if new_r:
                                streamed_reasoning_len += len(new_r)
                                accumulated_reasoning += new_r
                                yield AgentEvent(
                                    type="reasoning_chunk",
                                    data=new_r,
                                )

                            after_think = accumulated_content.split(
                                "</think>", 1
                            )[1]
                            if after_think and not tool_calls_dict:
                                yield AgentEvent(
                                    type="content_chunk",
                                    data=after_think,
                                )

                        elif (
                            not in_think_tag
                            and "<think>" not in accumulated_content
                        ):
                            if not tool_calls_dict:
                                yield AgentEvent(
                                    type="content_chunk",
                                    data=c_token,
                                )

                    # Tool-call stream.
                    t_calls = getattr(delta, "tool_calls", None)
                    if not t_calls:
                        continue

                    for tc in t_calls:
                        raw_index = getattr(tc, "index", None)
                        idx = raw_index if raw_index is not None else 0

                        if idx not in tool_calls_dict:
                            tool_calls_dict[idx] = {
                                "id": self._normalize_tool_call_id(
                                    getattr(tc, "id", None),
                                    idx,
                                    iteration,
                                ),
                                "name": "",
                                "arguments": "",
                            }

                        if getattr(tc, "id", None):
                            tool_calls_dict[idx]["id"] = tc.id

                        function = getattr(tc, "function", None)
                        if not function:
                            continue

                        incoming_name = getattr(function, "name", None)
                        if incoming_name:
                            tool_calls_dict[idx]["name"] = (
                                self._merge_streamed_tool_name(
                                    tool_calls_dict[idx]["name"],
                                    incoming_name,
                                )
                            )

                        incoming_args = getattr(function, "arguments", None)
                        if incoming_args is None:
                            continue

                        if isinstance(incoming_args, dict):
                            incoming_args = json.dumps(
                                incoming_args,
                                ensure_ascii=False,
                            )

                        if isinstance(incoming_args, str):
                            current_args = tool_calls_dict[idx]["arguments"]

                            # Ignore a duplicate complete chunk.
                            if not current_args:
                                tool_calls_dict[idx]["arguments"] = incoming_args
                            elif incoming_args == current_args:
                                pass
                            else:
                                # Normal streaming appends fragments.
                                tool_calls_dict[idx]["arguments"] += incoming_args

                if accumulated_reasoning:
                    yield AgentEvent(
                        type="reasoning_end",
                        data=accumulated_reasoning,
                    )

                # ---------------------------------------------------------
                # Tool execution branch
                # ---------------------------------------------------------
                if tool_calls_dict:
                    clean_pre_content = re.sub(
                        r"<(?:think|thought|reasoning)>.*?(?:</(?:think|thought|reasoning)>|$)",
                        "",
                        accumulated_content,
                        flags=re.DOTALL | re.IGNORECASE,
                    ).strip()

                    if clean_pre_content and not accumulated_reasoning:
                        accumulated_reasoning = clean_pre_content
                        yield AgentEvent(
                            type="reasoning_chunk",
                            data=clean_pre_content,
                        )
                        yield AgentEvent(
                            type="reasoning_end",
                            data=clean_pre_content,
                        )

                    parsed_tool_calls = self._build_parsed_tool_calls(
                        tool_calls_dict
                    )

                    # If the model produced tool-call chunks but none formed
                    # valid registered tools, do not send invalid tool calls
                    # into conversation history.
                    if not parsed_tool_calls:
                        yield AgentEvent(
                            type="error",
                            data="Model produced no valid registered tool call.",
                        )

                        # Give the model another chance to answer rather than
                        # terminating with a fabricated/unknown tool call.
                        conversation.append(
                            {
                                "role": "user",
                                "content": (
                                    "Use only the registered tool names exactly "
                                    "as provided. Do not concatenate tool names."
                                ),
                            }
                        )
                        continue

                    # Add only validated tool calls to assistant history.
                    conversation.append(
                        {
                            "role": "assistant",
                            "content": clean_pre_content or "",
                            "tool_calls": [
                                {
                                    "id": item["id"],
                                    "type": "function",
                                    "function": {
                                        "name": item["name"],
                                        "arguments": item["sanitized_json"],
                                    },
                                }
                                for item in parsed_tool_calls
                            ],
                        }
                    )

                    # Show every requested tool call before execution.
                    for item in parsed_tool_calls:
                        yield AgentEvent(
                            type="tool_call",
                            data=f"Invoking tool `{item['name']}`",
                            tool_name=item["name"],
                            tool_args=item["args"],
                            tool_call_id=item["id"],
                        )

                    def _exec_tool(tool_item):
                        func_name = tool_item["name"]
                        args = tool_item["args"]

                        try:
                            tool_fn = self.tools_map[func_name]
                            result = tool_fn(**args)
                        except Exception as ex:
                            result = {
                                "status": "error",
                                "message": (
                                    f"Execution error in {func_name}: {str(ex)}"
                                ),
                            }

                        return tool_item, result

                    # Execute independently requested tools concurrently.
                    # executor.map preserves parsed_tool_calls order while
                    # still running the submitted calls concurrently.
                    if len(parsed_tool_calls) == 1:
                        executed_results = [
                            _exec_tool(parsed_tool_calls[0])
                        ]
                    else:
                        with concurrent.futures.ThreadPoolExecutor(
                            max_workers=min(8, len(parsed_tool_calls))
                        ) as executor:
                            executed_results = list(
                                executor.map(_exec_tool, parsed_tool_calls)
                            )

                    # Emit results in the original tool-call order.
                    for tool_item, tool_result in executed_results:
                        yield AgentEvent(
                            type="tool_result",
                            data=tool_result,
                            tool_name=tool_item["name"],
                            tool_args=tool_item["args"],
                            tool_call_id=tool_item["id"],
                        )

                    # Feed all results back using their matching call IDs.
                    for tool_item, tool_result in executed_results:
                        conversation.append(
                            {
                                "role": "tool",
                                "tool_call_id": tool_item["id"],
                                "name": tool_item["name"],
                                "content": self._truncate_tool_content(
                                    json.dumps(
                                        tool_result,
                                        ensure_ascii=False,
                                    )
                                ),
                            }
                        )

                    # Continue so the model can synthesize the tool results
                    # or request another set of tools.
                    continue

                # ---------------------------------------------------------
                # Final text branch
                # ---------------------------------------------------------
                final_text = re.sub(
                    r"<(?:think|thought|reasoning)>.*?(?:</(?:think|thought|reasoning)>|$)",
                    "",
                    accumulated_content,
                    flags=re.DOTALL | re.IGNORECASE,
                ).strip()

                if not final_text and accumulated_content:
                    final_text = accumulated_content.strip()

                # Goal loop: an empty response is not a completed goal.
                # Nudge the model to continue working instead of stopping.
                if not final_text:
                    conversation.append(
                        {
                            "role": "user",
                            "content": (
                                "You returned an empty response. Continue "
                                "working toward the goal: call the next tool "
                                "you need, or give the final answer."
                            ),
                        }
                    )
                    continue

                final_response = final_text
                yield AgentEvent(
                    type="final_answer",
                    data=final_response,
                )
                return final_response

            except Exception as e:
                # Ollama pruned the conversation past its context window and
                # lost the user query. Compact the history and retry instead
                # of failing the whole turn.
                if self._is_lost_user_query_error(e) and compaction_retries < 2:
                    compaction_retries += 1
                    iteration -= 1  # Retry does not consume an iteration.
                    tool_limit = 2_000 if compaction_retries == 1 else 500
                    conversation = self._compact_conversation(
                        conversation, tool_limit
                    )
                    yield AgentEvent(
                        type="status",
                        data=(
                            "Conversation exceeded the model context window; "
                            "compacting history and retrying "
                            f"(attempt {compaction_retries}/2)..."
                        ),
                    )
                    continue

                error_msg = f"Agent execution error: {str(e)}"
                yield AgentEvent(type="error", data=error_msg)
                return error_msg

        # Iteration budget exhausted while the model was still calling tools:
        # force a final answer from everything gathered instead of returning
        # a placeholder.
        yield AgentEvent(type="status", data="Composing final answer...")
        conversation.append(
            {
                "role": "user",
                "content": (
                    "Stop calling tools. Using everything gathered above, "
                    "give the best final answer to my original request now."
                ),
            }
        )
        try:
            response = litellm.completion(
                model=self.model_name,
                messages=conversation,
                temperature=0.2,
                stream=False,
                **completion_kwargs,
            )
            content = response.choices[0].message.content or ""
            content = re.sub(
                r"<(?:think|thought|reasoning)>.*?(?:</(?:think|thought|reasoning)>|$)",
                "",
                content,
                flags=re.DOTALL | re.IGNORECASE,
            ).strip()
            final_response = content or final_response
        except Exception:
            pass

        fallback_msg = final_response or "Completed tool operations."
        yield AgentEvent(type="final_answer", data=fallback_msg)
        return fallback_msg