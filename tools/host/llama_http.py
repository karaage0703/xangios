"""One request to an operator-selected loopback chat server.

Run under llama_chat.respond so its deadline also covers a slow HTTP peer. Never
follow redirects, forward an API key or send reasoning and tool calls to the caller.
"""

import http.client
import json
import sys

MAX_HTTP = 128 * 1024


def chat(port, model, count, question, timeout):
    request = {
        "model": model,
        "messages": [{"role": "user", "content": question}],
        "max_tokens": count,
        "temperature": 0,
        "stream": False,
        "chat_template_kwargs": {"enable_thinking": False},
    }
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        conn.request(
            "POST",
            "/v1/chat/completions",
            json.dumps(request, ensure_ascii=False).encode(),
            {"Content-Type": "application/json"},
        )
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError
        body = response.read(MAX_HTTP + 1)
        if len(body) > MAX_HTTP or response.length:
            raise ValueError
    finally:
        conn.close()

    result = json.loads(body.decode("utf-8"))
    if result["model"] != model:
        raise ValueError
    (choice,) = result["choices"]
    message = choice["message"]
    if (
        choice["finish_reason"] != "stop"
        or message["role"] != "assistant"
        or message.get("tool_calls")
        or message.get("function_call")
        or not isinstance(message["content"], str)
        or not message["content"].strip()
    ):
        raise ValueError
    return message["content"].encode("utf-8")


if __name__ == "__main__":
    port, model, count, timeout = sys.argv[1:]
    prompt = sys.stdin.buffer.read(513)
    if not 1 <= len(prompt) <= 512:
        sys.exit(1)
    sys.stdout.buffer.write(
        chat(int(port), model, int(count), prompt.decode("utf-8"), int(timeout))
    )
