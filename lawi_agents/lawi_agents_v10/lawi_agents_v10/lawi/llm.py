"""Thin Claude client. Used only by the answer node (lawi/answer.py).

AnthropicLLM calls the Messages API with the system prompt marked for prompt caching (the layered prompt is large and
identical between turns). FakeLLM is for tests and the offline eval: it never touches the network. Nothing here decides what is
safe to send: lawi/guardrails.py checks every reply."""
import logging

log = logging.getLogger('lawi.llm')
DEFAULT_MODEL = 'claude-sonnet-5-5'


class LLMError(RuntimeError):
    pass


class AnthropicLLM:
    def __init__(self, api_key, model=DEFAULT_MODEL, max_tokens=600, timeout=20.0):
        if not api_key: raise LLMError('ANTHROPIC_API_KEY is not set')
        import anthropic                     # imported late so the offline tests and LAWI_LLM=off never need the package
        self._client = anthropic.Anthropic(api_key=api_key, timeout=timeout, max_retries=1)
        self.model, self.max_tokens = model, max_tokens

    def complete(self, system, messages):
        try:
            r = self._client.messages.create(
                model=self.model, max_tokens=self.max_tokens,
                system=[{'type': 'text', 'text': system, 'cache_control': {'type': 'ephemeral'}}], messages=messages)
        except Exception as e:                # network, rate limit, overload: the caller falls back to the deterministic answer
            raise LLMError(type(e).__name__) from e
        return ''.join(b.text for b in r.content if getattr(b, 'type', '') == 'text').strip()


class FakeLLM:
    """replies: a list used in order (the last repeats), or a function (system, messages) -> text. Records every call."""
    def __init__(self, replies='OK.'):
        self.replies, self.calls, self._i = replies, [], 0

    def complete(self, system, messages):
        self.calls.append({'system': system, 'messages': [dict(m) for m in messages]})
        if callable(self.replies): return self.replies(system, messages)
        if isinstance(self.replies, str): return self.replies
        r = self.replies[min(self._i, len(self.replies) - 1)]; self._i += 1
        if isinstance(r, Exception): raise r
        return r


def make_llm(api_key, model=DEFAULT_MODEL):
    """None when no key is configured: the answer node then stays off and the deterministic path answers."""
    return AnthropicLLM(api_key, model) if api_key else None
