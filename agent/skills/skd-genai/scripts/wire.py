"""OpenAI Responses events, with a projection for Chat Completions clients."""

import time

from dialogue import Call, ident


def events(body, source):
    rid = ident("resp_")
    answer = {
        "id": rid, "object": "response", "created_at": int(time.time()),
        "status": "in_progress", "model": body["model"], "error": None,
        "incomplete_details": None, "output": [], "usage": None,
        "parallel_tool_calls": body.get("parallel_tool_calls", True),
        "previous_response_id": body.get("previous_response_id"),
        "tool_choice": body.get("tool_choice", "auto"), "tools": body.get("tools", []),
        "metadata": body.get("metadata", {}), "instructions": body.get("instructions"),
        "store": body.get("store", True),
    }
    yield {"type": "response.created", "response": answer}
    yield {"type": "response.in_progress", "response": answer}
    output = []
    text = []
    for part in source:
        if isinstance(part, Call):
            item = dict(part.item(), id=ident("fc_"), status="completed")
            index = len(output)
            location = {"output_index": index, "item_id": item["id"]}
            yield {"type": "response.output_item.added", "output_index": index,
                   "item": dict(item, status="in_progress", arguments="")}
            yield {"type": "response.function_call_arguments.delta", **location, "delta": part.arguments}
            yield {"type": "response.function_call_arguments.done", **location,
                   "name": part.name, "arguments": part.arguments}
            yield {"type": "response.output_item.done", "output_index": index, "item": item}
            output.append(item)
        elif part:
            if not text:
                msg = {"id": ident("msg_"), "type": "message", "role": "assistant",
                       "status": "in_progress", "content": []}
                block = {"type": "output_text", "text": "", "annotations": [], "logprobs": []}
                location = {"item_id": msg["id"], "output_index": 0, "content_index": 0}
                yield {"type": "response.output_item.added", "output_index": 0, "item": msg}
                yield {"type": "response.content_part.added", **location, "part": block}
            text.append(part)
            yield {"type": "response.output_text.delta", **location, "delta": part, "logprobs": []}
    if text:
        block = dict(block, text="".join(text))
        msg = dict(msg, content=[block], status="completed")
        yield {"type": "response.output_text.done", **location, "text": block["text"], "logprobs": []}
        yield {"type": "response.content_part.done", **location, "part": block}
        yield {"type": "response.output_item.done", "output_index": 0, "item": msg}
        output.append(msg)
    if not output:
        raise RuntimeError("模型未返回有效内容。")
    yield {"type": "response.completed", "response": dict(
        answer, output=output, status="completed", completed_at=int(time.time()))}


def chat_result(response):
    result = {"id": response["id"].replace("resp_", "chatcmpl-"), "model": response["model"],
              "object": "chat.completion", "created": response["created_at"]}
    calls = [{"id": item["call_id"], "type": "function",
              "function": {"name": item["name"], "arguments": item["arguments"]}}
             for item in response["output"] if item["type"] == "function_call"]
    msg = {"role": "assistant", "content": None}
    if calls:
        msg["tool_calls"] = calls
    else:
        msg["content"] = response["output"][0]["content"][0]["text"]
    result["choices"] = [{"index": 0, "message": msg, "finish_reason": "tool_calls" if calls else "stop"}]
    return result


def chat_chunks(source):
    for event in source:
        kind = event["type"]
        finish = None
        if kind == "response.created":
            info = event["response"]
            header = {"id": info["id"].replace("resp_", "chatcmpl-"), "model": info["model"],
                      "object": "chat.completion.chunk", "created": info["created_at"]}
            delta = {"role": "assistant"}
        elif kind == "response.output_text.delta":
            delta = {"content": event["delta"]}
        elif kind == "response.output_item.added" and event["item"]["type"] == "function_call":
            item = event["item"]
            delta = {"tool_calls": [{"index": event["output_index"], "id": item["call_id"],
                                     "type": "function", "function": {"name": item["name"], "arguments": ""}}]}
        elif kind == "response.function_call_arguments.delta":
            delta = {"tool_calls": [{"index": event["output_index"], "function": {"arguments": event["delta"]}}]}
        elif kind == "response.completed":
            delta = {}
            finish = "tool_calls" if event["response"]["output"][0]["type"] == "function_call" else "stop"
        else:
            continue
        yield {**header, "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}
